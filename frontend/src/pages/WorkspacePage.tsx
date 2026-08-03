import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate, useSearchParams } from 'react-router-dom';
import { CopilotChat } from '@copilotkit/react-ui';
import {
  ArrowLeft,
  Plus,
  FileText,
  Lightbulb,
  TrendingUp,
  Briefcase,
  Rocket,
  Users,
  DollarSign,
  Target,
  MessageSquare,
  Trash2,
  PlusCircle,
  Activity,
  Pencil,
  Check,
  X,
  PanelRightClose,
  PanelRightOpen,
  Download,
  Copy,
  Clock,
  RefreshCw,
  Sparkle,
  Loader2,
  Settings,
} from 'lucide-react';
import { HITLActions } from '../components/HITLActions';
import { DataRoomPanel } from '../components/DataRoomPanel';
import { CardItem } from '../components/CardItem';
import { ReadinessPanel, useReadiness } from '../components/ReadinessPanel';
import { ChatHistorySeeder } from '../components/ChatHistorySeeder';
import { ExportStatusBadge } from '../components/ExportStatusBadge';
import { BPVisibilitySelector } from '../components/BPVisibilitySelector';
import { BPTeaserEditor } from '../components/BPTeaserEditor';
import { EntrepreneurDiscoverableToggle } from '../components/EntrepreneurDiscoverableToggle';
import { UserMenu } from '../components/UserMenu';
import { SuggestionChips, welcomeFor } from '../components/AgentChatHelpers';
import { ChatHeader, HeaderIconBtn } from '../components/ChatHeader';
import { useAuth } from '../contexts/AuthContext';
import {
  getEntrepreneur,
  getBusinessPlanStructure,
  createBusinessPlan,
  updateBusinessPlan,
  deleteBusinessPlan,
  getConversations,
  getConversation,
  getLatestConversation,
  createConversation,
  deleteConversation,
  updateConversationTitle,
  generateInvestorPack,
  getExportJob,
  getPendingChanges,
  acceptAllChanges,
  undoAllChanges,
  PendingChange,
  Entrepreneur,
  BusinessPlan,
  Conversation,
  Message,
} from '../services/api';
import { useWebSocket, ExportStatusPayload } from '../hooks/useWebSocket';
import { toast } from '../components/Toast';
import { confirmDialog } from '../components/ConfirmDialog';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '../components/ui/dialog';
import { Button } from '../components/ui/button';
import { Package } from 'lucide-react';

const iconMap: Record<string, React.ElementType> = {
  FileText,
  Lightbulb,
  TrendingUp,
  Briefcase,
  Rocket,
  Users,
  DollarSign,
  Target,
};

export function WorkspacePage() {
  const { entrepreneurId, bpId } = useParams<{
    entrepreneurId: string;
    bpId?: string;
  }>();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  // "New plan" entry intent (?new=1 from the home page) — skips the
  // resume-latest-draft redirect and opens the create dialog instead.
  const wantsNewPlan = searchParams.get('new') === '1';
  const { user } = useAuth();

  // Smart back: prefer browser history when available (so returning
  // from a workspace lands on whatever you came from — admin dashboard,
  // entrepreneur home, etc). For deep-linked entries with no history,
  // fall back to a role-aware default. Admin defaults to /admin to
  // avoid the EntrepreneurHomePage loader trap; everyone else goes to
  // their workspace home.
  const fallbackHomePath =
    user?.role === 'admin' ? '/admin' : '/app/entrepreneur';
  const goHome = () => {
    const idx = (window.history.state as { idx?: number } | null)?.idx ?? 0;
    if (idx > 0) navigate(-1);
    else navigate(fallbackHomePath);
  };

  const [entrepreneur, setEntrepreneur] = useState<Entrepreneur | null>(null);
  const [businessPlan, setBusinessPlan] = useState<BusinessPlan | null>(null);
  const [activeTab, setActiveTab] = useState<string>('executive-summary');
  // Bumped on every BP content refresh so the readiness panel re-scores.
  const [bpVersion, setBpVersion] = useState(0);
  // Cards the agent touched that still await accept/undo, keyed by card id
  // at render time.
  const [pendingChanges, setPendingChanges] = useState<PendingChange[]>([]);
  const [bulkReviewing, setBulkReviewing] = useState(false);
  // One readiness fetch feeds both the sidebar status pills and the strip.
  const readiness = useReadiness(entrepreneurId, bpId, bpVersion);
  const [loading, setLoading] = useState(true);
  const [showNewBPForm, setShowNewBPForm] = useState(false);
  const [newBPTitle, setNewBPTitle] = useState('');
  const [creating, setCreating] = useState(false);

  // Conversation state — per-BP, never global. Each BP gets its own
  // sessionStorage slot so opening a different BP can never surface the
  // previous BP's conversation in the chat surface.
  const convStorageKey = bpId ? `conversation_id:${bpId}` : null;
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [currentConversationId, setCurrentConversationId] = useState<
    string | null
  >(convStorageKey ? sessionStorage.getItem(convStorageKey) : null);
  const [showConversationList, setShowConversationList] = useState(false);
  const [conversationKey, setConversationKey] = useState(0); // Key to force CopilotChat refresh
  const [historicalMessages, setHistoricalMessages] = useState<Message[]>([]);
  const [editingConvId, setEditingConvId] = useState<string | null>(null);
  const [editingConvTitle, setEditingConvTitle] = useState('');
  const [showBPMenu, setShowBPMenu] = useState(false);
  const [renamingBP, setRenamingBP] = useState(false);
  const [renameBPValue, setRenameBPValue] = useState('');
  const [chatCollapsed, setChatCollapsed] = useState(false);

  // Investor Pack export state
  const [exportStatus, setExportStatus] = useState<ExportStatusPayload | null>(
    null,
  );
  const [exportRefreshToken, setExportRefreshToken] = useState(0);
  // Terminal states count as idle — exportStatus is never cleared.
  const packInProgress =
    exportStatus !== null &&
    !['complete', 'failed'].includes(exportStatus.status);
  // Deep-link target for the Data Room ("open last export folder"). Carries a
  // nonce so re-clicking the same folder re-navigates, and so plain sidebar
  // visits don't re-consume a stale link.
  const [dataRoomLink, setDataRoomLink] = useState<
    { path: string; token: number } | undefined
  >(undefined);

  // Polling fallback: if the WebSocket drops mid-export no terminal event
  // ever arrives and the Investor Pack button would stay disabled forever.
  useEffect(() => {
    if (!packInProgress || !exportStatus?.job_id) return;
    const jobId = exportStatus.job_id;
    const timer = setInterval(async () => {
      try {
        const job = await getExportJob(jobId);
        setExportStatus({
          job_id: job.job_id,
          status: job.status as ExportStatusPayload['status'],
          step: job.step,
          progress: job.progress,
          folder_path: job.folder_path ?? undefined,
          files: job.files,
          error: job.error ?? undefined,
        });
      } catch {
        // Transient — keep polling; the WS may still deliver the event.
      }
    }, 8000);
    return () => clearInterval(timer);
  }, [packInProgress, exportStatus?.job_id]);

  // Workflow status state
  const [workflowStatus, setWorkflowStatus] = useState<string | null>(null);
  const [currentStep, setCurrentStep] = useState<string | null>(null);
  const [agentActivity, setAgentActivity] = useState<string | null>(null);

  // WebSocket callbacks
  const handleWorkflowUpdate = useCallback((data: Record<string, unknown>) => {
    setWorkflowStatus(data.status as string);
    setCurrentStep(data.current_step as string);
  }, []);

  // Refresh function (defined here to be used in callbacks)
  const refreshBPInternal = async () => {
    if (!entrepreneurId || !bpId) return;
    try {
      const bpData = await getBusinessPlanStructure(entrepreneurId, bpId);
      setBusinessPlan(bpData);
      // Bump so the readiness panel re-scores after any content change.
      setBpVersion((v) => v + 1);
    } catch (error) {
      console.error('Failed to refresh BP:', error);
    }
    // Agent writes land as "unreviewed" — pull the diffs alongside the
    // content so a change never renders without its review affordance.
    void refreshPendingInternal();
  };

  const refreshPendingInternal = async () => {
    if (!entrepreneurId || !bpId) return;
    try {
      setPendingChanges(await getPendingChanges(entrepreneurId, bpId));
    } catch (error) {
      console.error('Failed to load pending changes:', error);
    }
  };

  const handleDataChange = useCallback(
    (entityType: string, _entityId: string, _data: Record<string, unknown>) => {
      // Auto-refresh BP when cards are updated
      if (entityType === 'card' && bpId) {
        refreshBPInternal();
      }
    },
    [bpId, entrepreneurId],
  );

  const handleAgentAction = useCallback(
    (agentName: string, action: string, _data: Record<string, unknown>) => {
      setAgentActivity(`${agentName}: ${action}`);

      // Clear activity indicator after 3 seconds
      setTimeout(() => {
        setAgentActivity(null);
      }, 3000);
    },
    [],
  );

  // WebSocket connection
  const handleExportStatus = useCallback((payload: ExportStatusPayload) => {
    setExportStatus(payload);
    if (payload.status === 'complete') {
      toast.success('Investor pack ready — see Data Room');
      setExportRefreshToken((n) => n + 1);
    } else if (payload.status === 'failed') {
      toast.error(`Investor pack failed: ${payload.error ?? 'unknown error'}`);
    }
  }, []);

  const { isConnected: wsConnected } = useWebSocket({
    entrepreneurId,
    businessPlanId: bpId,
    onWorkflowUpdate: handleWorkflowUpdate,
    onDataChange: handleDataChange,
    onAgentAction: handleAgentAction,
    onExportStatus: handleExportStatus,
  });

  // Persist the active conversation per-BP so each BP keeps its own
  // continuity. The previous global key caused conversations to leak
  // across BPs (Alaa's chat showing up under Imane's BP).
  useEffect(() => {
    if (!convStorageKey) return;
    if (currentConversationId) {
      sessionStorage.setItem(convStorageKey, currentConversationId);
    } else {
      sessionStorage.removeItem(convStorageKey);
    }
    // Dispatch custom event to notify EntrepreneurCopilotKit of the change
    window.dispatchEvent(new Event('conversationChanged'));
  }, [currentConversationId, convStorageKey]);

  // Reset conversation state whenever the active BP changes — drop the
  // previous BP's history, pick up the new BP's saved conversation (if
  // any), and force CopilotChat to remount so the message stream is
  // empty until the seeder fills it from the new BP's storage.
  useEffect(() => {
    setHistoricalMessages([]);
    setCurrentConversationId(
      convStorageKey ? sessionStorage.getItem(convStorageKey) : null,
    );
    setConversationKey((k) => k + 1);
  }, [bpId, convStorageKey]);

  // Load conversations scoped to the current BP — never the entrepreneur's
  // global list. Otherwise the History panel would surface conversations
  // from BP X while the user is working on BP Y.
  useEffect(() => {
    if (!entrepreneurId) return;
    let alive = true;
    (async () => {
      try {
        const convs = await getConversations(entrepreneurId, bpId);
        if (alive) setConversations(convs);
      } catch (error) {
        if (alive) console.error('Failed to load conversations:', error);
      }
    })();
    return () => {
      alive = false;
    };
  }, [entrepreneurId, bpId]);

  // Auto-restore conversation messages when the user opens a BP that has
  // a saved conversation — and ALSO sanity-check that the conversation
  // actually belongs to the current BP. If the backend returns a
  // conversation for a different BP (shouldn't happen, but be safe), we
  // drop it instead of seeding it into this BP's chat.
  useEffect(() => {
    if (!bpId || !convStorageKey || !entrepreneurId) return;
    const savedConvId = sessionStorage.getItem(convStorageKey);
    let alive = true;
    (async () => {
      try {
        let convData: (Conversation & { messages: Message[] }) | null = null;
        if (savedConvId) {
          convData = await getConversation(savedConvId);
        } else {
          // Cold load (fresh browser session): no saved pointer, but the
          // backend may still have this BP's conversations — resume the
          // most recent one so the founder doesn't lose context. The
          // latest endpoint returns metadata only, so fetch the full
          // conversation (with messages) once we know its id.
          const latest = await getLatestConversation(entrepreneurId, bpId);
          if (!latest?.id || !alive) return;
          convData = await getConversation(latest.id);
        }
        if (!alive) return;
        // Backend tracks each conversation's business_plan_id. If we got
        // back a stale pointer to a different BP's conversation, discard.
        const ownsThisBp =
          !convData.business_plan_id || convData.business_plan_id === bpId;
        if (!ownsThisBp) {
          sessionStorage.removeItem(convStorageKey);
          setCurrentConversationId(null);
          return;
        }
        if (!savedConvId && convData.id) {
          // Adopt the resumed conversation so the copilot continues it.
          setCurrentConversationId(convData.id);
        }
        const messages = convData.messages || [];
        const displayMessages = messages.filter(
          (m: Message) =>
            m.role === 'user' || (m.role === 'assistant' && m.content),
        );
        if (displayMessages.length > 0) {
          setHistoricalMessages(displayMessages);
        }
      } catch {
        if (!alive) return;
        sessionStorage.removeItem(convStorageKey);
        setCurrentConversationId(null);
      }
    })();
    return () => {
      alive = false;
    };
  }, [bpId, convStorageKey, entrepreneurId]);

  // Load entrepreneur data — guarded against stale fetches when the user
  // switches BPs faster than the network responds.
  useEffect(() => {
    if (!entrepreneurId) return;
    let alive = true;

    const loadData = async () => {
      try {
        const entrepreneurData = await getEntrepreneur(entrepreneurId);
        if (!alive) return;
        setEntrepreneur(entrepreneurData);

        if (bpId) {
          const [bpData, pending] = await Promise.all([
            getBusinessPlanStructure(entrepreneurId, bpId),
            // Changes survive a reload — an agent edit left unreviewed
            // yesterday must still show its diff today.
            getPendingChanges(entrepreneurId, bpId).catch(() => []),
          ]);
          if (!alive) return;
          setBusinessPlan(bpData);
          setPendingChanges(pending);
        } else if (wantsNewPlan) {
          // "New plan" intent (?new=1): don't resume the latest draft —
          // open the create dialog so the founder names a fresh plan.
          if (!alive) return;
          setShowNewBPForm(true);
        } else if (
          entrepreneurData.business_plans &&
          entrepreneurData.business_plans.length > 0
        ) {
          if (!alive) return;
          const firstBP = entrepreneurData.business_plans[0];
          navigate(`/workspace/${entrepreneurId}/${firstBP.id}`, {
            replace: true,
          });
        }
      } catch (error) {
        if (alive) console.error('Failed to load data:', error);
      } finally {
        if (alive) setLoading(false);
      }
    };

    loadData();
    return () => {
      alive = false;
    };
  }, [entrepreneurId, bpId, navigate, wantsNewPlan]);

  const handleAcceptAll = async () => {
    if (!entrepreneurId || !bpId) return;
    setBulkReviewing(true);
    try {
      const n = await acceptAllChanges(entrepreneurId, bpId);
      await refreshBPInternal();
      toast.success(`Accepted ${n} change${n === 1 ? '' : 's'}`);
    } catch (error) {
      console.error('Accept all failed:', error);
      toast.error('Could not accept the changes');
    } finally {
      setBulkReviewing(false);
    }
  };

  const handleUndoAll = async () => {
    if (!entrepreneurId || !bpId) return;
    const ok = await confirmDialog({
      title: `Undo all ${pendingChanges.length} change${pendingChanges.length === 1 ? '' : 's'}?`,
      description:
        'Edited cards revert to their previous content. Cards the agent created are removed.',
      destructive: true,
      confirmLabel: 'Undo all',
    });
    if (!ok) return;
    setBulkReviewing(true);
    try {
      const n = await undoAllChanges(entrepreneurId, bpId);
      await refreshBPInternal();
      toast.success(`Undid ${n} change${n === 1 ? '' : 's'}`);
    } catch (error) {
      console.error('Undo all failed:', error);
      toast.error('Could not undo the changes');
    } finally {
      setBulkReviewing(false);
    }
  };

  const handleCreateBP = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!entrepreneurId || !newBPTitle.trim()) return;

    setCreating(true);
    try {
      const bp = await createBusinessPlan(entrepreneurId, newBPTitle);
      setShowNewBPForm(false);
      setNewBPTitle('');
      toast.success(`Created "${bp.title}"`);
      navigate(`/workspace/${entrepreneurId}/${bp.id}`);
    } catch (error) {
      console.error('Failed to create BP:', error);
      toast.error('Could not create business plan');
    } finally {
      setCreating(false);
    }
  };

  const handleSelectBP = (bp: { id: string }) => {
    navigate(`/workspace/${entrepreneurId}/${bp.id}`);
  };

  const refreshBP = refreshBPInternal;

  const refreshConversations = async () => {
    if (!entrepreneurId) return;
    try {
      // Scope to the BP — an unscoped fetch resurfaces the cross-BP
      // conversation leak fixed in 1ed7512 via the refresh path.
      const convs = await getConversations(entrepreneurId, bpId);
      setConversations(convs);
    } catch (error) {
      console.error('Failed to refresh conversations:', error);
    }
  };

  const handleNewConversation = async () => {
    if (!entrepreneurId) return;
    try {
      const conv = await createConversation(entrepreneurId, undefined, bpId);
      setCurrentConversationId(conv.id);
      setHistoricalMessages([]); // Clear history for new conversation
      setConversationKey((k) => k + 1); // Force CopilotChat refresh
      setShowConversationList(false);
      await refreshConversations();
      toast.success('Started new conversation');
    } catch (error) {
      console.error('Failed to create conversation:', error);
      toast.error('Could not start new conversation');
    }
  };

  const handleSelectConversation = async (convId: string) => {
    setShowConversationList(false);

    try {
      // Fetch the conversation with messages
      const convData = await getConversation(convId);
      const messages = convData.messages || [];

      // Filter to only show user and assistant messages (not tool messages)
      const displayMessages = messages.filter(
        (m) => m.role === 'user' || (m.role === 'assistant' && m.content),
      );

      setHistoricalMessages(displayMessages);
      setCurrentConversationId(convId);
      setConversationKey((k) => k + 1); // Force CopilotChat refresh
    } catch (error) {
      console.error('Failed to load conversation:', error);
      setHistoricalMessages([]);
    }
  };

  const handleDeleteConversation = async (convId: string) => {
    const ok = await confirmDialog({
      title: 'Delete this conversation?',
      description: 'This cannot be undone.',
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteConversation(convId);
      if (currentConversationId === convId) {
        setCurrentConversationId(null);
        setConversationKey((k) => k + 1);
      }
      await refreshConversations();
      toast.success('Conversation deleted');
    } catch (error) {
      console.error('Failed to delete conversation:', error);
      toast.error('Could not delete conversation');
    }
  };

  const handleRenameConversation = async (convId: string) => {
    const title = editingConvTitle.trim();
    if (!title) {
      setEditingConvId(null);
      return;
    }
    try {
      await updateConversationTitle(convId, title);
      setEditingConvId(null);
      setEditingConvTitle('');
      await refreshConversations();
      toast.success('Conversation renamed');
    } catch (error) {
      console.error('Failed to rename conversation:', error);
      toast.error('Could not rename conversation');
    }
  };

  const handleRenameBP = async () => {
    if (!entrepreneurId || !bpId) return;
    const title = renameBPValue.trim();
    if (!title) {
      setRenamingBP(false);
      return;
    }
    try {
      await updateBusinessPlan(entrepreneurId, bpId, { title });
      setRenamingBP(false);
      setShowBPMenu(false);
      setBusinessPlan((prev) => (prev ? { ...prev, title } : prev));
      if (entrepreneur?.business_plans) {
        setEntrepreneur({
          ...entrepreneur,
          business_plans: entrepreneur.business_plans.map((b) =>
            b.id === bpId ? { ...b, title } : b,
          ),
        });
      }
      toast.success('Business plan renamed');
    } catch (error) {
      console.error('Failed to rename BP:', error);
      toast.error('Could not rename business plan');
    }
  };

  const handleExport = (fmt: 'markdown' | 'html') => {
    if (!bpId) return;
    // Relative path so the download goes through whatever host the page
    // is loaded from (localhost, DDNS, tunnel, etc.).
    const BACKEND_URL = import.meta.env.VITE_API_URL || '';
    const url = `${BACKEND_URL}/api/v1/export/business-plan/${bpId}?format=${fmt}`;
    window.open(url, '_blank');
    toast.success(`Exporting as ${fmt.toUpperCase()}`);
  };

  const handleGenerateInvestorPack = async () => {
    if (!bpId) return;
    try {
      const resp = await generateInvestorPack(bpId, entrepreneurId);
      toast.success('Investor pack queued — you will see live progress.');
      setExportStatus({
        job_id: resp.job_id,
        status: 'started',
        step: 'Preparing export folder',
        progress: 1,
      });
    } catch (error) {
      console.error('Failed to start investor pack:', error);
      toast.error('Could not start investor pack');
    }
  };

  const handleOpenExportFolder = (folderPath?: string) => {
    // Navigate the Data Room panel to the export folder (or its root).
    // Fresh token per click so repeating the same folder re-navigates.
    if (folderPath) setDataRoomLink({ path: folderPath, token: Date.now() });
    setActiveTab('__data_room__');
  };

  const handleDuplicateBP = async () => {
    if (!entrepreneurId || !bpId || !businessPlan) return;
    try {
      const { duplicateBusinessPlan } = await import('../services/api');
      const newBP = await duplicateBusinessPlan(entrepreneurId, bpId);
      toast.success(`Duplicated as "${newBP.title}"`);
      if (entrepreneur?.business_plans) {
        setEntrepreneur({
          ...entrepreneur,
          business_plans: [...entrepreneur.business_plans, newBP],
        });
      }
      navigate(`/workspace/${entrepreneurId}/${newBP.id}`);
    } catch (error) {
      console.error('Failed to duplicate BP:', error);
      toast.error('Could not duplicate business plan');
    }
  };

  const handleDeleteBP = async () => {
    if (!entrepreneurId || !bpId) return;
    const ok = await confirmDialog({
      title: `Delete "${businessPlan?.title}" and all its content?`,
      description: 'This cannot be undone.',
      destructive: true,
    });
    if (!ok) return;
    try {
      await deleteBusinessPlan(entrepreneurId, bpId);
      toast.success('Business plan deleted');
      setShowBPMenu(false);
      const remaining = (entrepreneur?.business_plans || []).filter(
        (b) => b.id !== bpId,
      );
      if (remaining.length > 0) {
        navigate(`/workspace/${entrepreneurId}/${remaining[0].id}`);
      } else {
        navigate(`/workspace/${entrepreneurId}`);
      }
      if (entrepreneur) {
        setEntrepreneur({ ...entrepreneur, business_plans: remaining });
      }
      setBusinessPlan(null);
    } catch (error) {
      console.error('Failed to delete BP:', error);
      toast.error('Could not delete business plan');
    }
  };

  if (loading) {
    return (
      <div className='min-h-screen flex items-center justify-center'>
        <div className='animate-spin rounded-full h-12 w-12 border-b-2 border-accent'></div>
      </div>
    );
  }

  const activeTabData = businessPlan?.tabs?.find((t) => t.slug === activeTab);

  // Unreviewed agent changes per section, so the sidebar can flag where the
  // work landed — the agent often edits a section you aren't looking at.
  const tabChangeCounts = pendingChanges.reduce<Record<string, number>>(
    (acc, c) => {
      acc[c.tab_slug] = (acc[c.tab_slug] ?? 0) + 1;
      return acc;
    },
    {},
  );

  return (
    <div className='h-screen bg-bg-canvas flex overflow-hidden'>
      {/* Register HITL actions for CopilotKit (hooks only, no visual output) */}
      <HITLActions />

      {/* Main Content Area */}
      <div className='flex-1 flex flex-col min-w-0'>
        {/* Slim Linear/Vercel-style chrome — breadcrumb + status + actions */}
        <header
          className='bg-bg-subtle border-b border-border flex items-center'
          style={{ height: 52, paddingInline: 16, gap: 10, flexShrink: 0 }}
        >
          <button
            onClick={goHome}
            className='inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors shrink-0'
            style={{ width: 28, height: 28 }}
            title='Back'
            aria-label='Back'
          >
            <ArrowLeft className='w-4 h-4' />
          </button>
          <div className='flex items-baseline gap-2 min-w-0'>
            <span
              className='text-ink truncate'
              style={{
                fontSize: 14,
                fontWeight: 600,
                letterSpacing: '-0.005em',
              }}
            >
              {entrepreneur?.company || entrepreneur?.name}
            </span>
            {entrepreneur?.industry && (
              <span
                className='text-ink-faint truncate'
                style={{ fontSize: 11 }}
              >
                · {entrepreneur.industry}
              </span>
            )}
          </div>

          {/* Zone A cont. — plan switcher sits with the identity, not with
              the actions: which plan you're in is location, not a command. */}
          {entrepreneur?.business_plans &&
            entrepreneur.business_plans.length > 0 && (
              <>
                <span className='text-ink-faint shrink-0' style={{ fontSize: 13 }}>
                  /
                </span>
                <select
                  value={bpId || ''}
                  onChange={(e) =>
                    e.target.value && handleSelectBP({ id: e.target.value })
                  }
                  title='Switch business plan'
                  className='bg-transparent border border-transparent hover:bg-bg-muted hover:border-border rounded-md outline-none focus:border-accent focus:shadow-glow transition-all text-ink cursor-pointer max-w-[190px] truncate'
                  style={{ height: 28, padding: '0 6px', fontSize: 13, fontWeight: 500 }}
                >
                  <option value=''>Select Business Plan</option>
                  {entrepreneur.business_plans.map((bp) => (
                    <option
                      key={bp.id}
                      value={bp.id}
                    >
                      {bp.title}
                    </option>
                  ))}
                </select>
              </>
            )}

          {/* Zones B–D — status (only when there IS status), then actions */}
          <div className='flex items-center gap-2 ml-auto'>
            {/* One status cluster, first match wins, silent when healthy.
                Four permanent indicators (ws dot / agent activity / workflow
                / export badge) previously occupied the header full-time just
                to report "fine". Idle-but-exported state moved into the plan
                menu, where "last pack · 3d" belongs as a fact rather than a
                status. */}
            {!wsConnected ? (
              <span className='pill pill-danger' title='Real-time updates disconnected'>
                <span className='inline-block rounded-full bg-danger animate-pulse' style={{ width: 5, height: 5 }} aria-hidden />
                Offline
              </span>
            ) : exportStatus?.status === 'failed' ? (
              <span className='pill pill-danger' title={exportStatus.error ?? 'Export failed'}>
                Export failed
              </span>
            ) : packInProgress ? (
              <span className='pill pill-info' title={exportStatus?.step ?? 'Generating investor pack'}>
                <Loader2 className='w-3 h-3 animate-spin' />
                <span className='truncate' style={{ maxWidth: 130 }}>
                  {exportStatus?.step ?? 'Packing…'}
                </span>
              </span>
            ) : agentActivity ? (
              <span className='pill pill-info' title={agentActivity}>
                <Activity className='w-3 h-3 animate-pulse-soft' />
                <span className='truncate' style={{ maxWidth: 130 }}>
                  {agentActivity}
                </span>
              </span>
            ) : workflowStatus && workflowStatus !== 'completed' ? (
              <span className='pill pill-warn' title={`Workflow: ${workflowStatus}`}>
                <span className='inline-block rounded-full bg-warn animate-pulse-soft' style={{ width: 5, height: 5 }} aria-hidden />
                <span className='truncate' style={{ maxWidth: 130 }}>
                  {currentStep || workflowStatus}
                </span>
              </span>
            ) : null}

            {bpId && businessPlan && <BPVisibilitySelector bpId={bpId} />}
            {/* Primary CTA — the Investor Pack was buried in the pencil
                  dropdown; it's the product's flagship output, so it gets a
                  first-class header button with live progress feedback. */}
            {bpId && businessPlan && (
              <button
                onClick={handleGenerateInvestorPack}
                disabled={packInProgress}
                title={
                  exportStatus?.status === 'failed'
                    ? `Export failed — ${exportStatus.error ?? 'unknown error'}. Click to retry.`
                    : 'Generate the Investor Pack — Excel · Word · PDF'
                }
                className={`inline-flex items-center gap-1.5 px-2.5 rounded-sm text-xs font-medium transition-colors disabled:opacity-60 disabled:cursor-not-allowed ${
                  exportStatus?.status === 'failed'
                    ? 'bg-danger text-white hover:bg-danger/90'
                    : 'bg-accent text-white hover:bg-accent-hover'
                }`}
                style={{ height: 28 }}
              >
                {packInProgress ? (
                  <span className='h-3 w-3 animate-spin rounded-full border-[1.5px] border-white/40 border-t-white' />
                ) : exportStatus?.status === 'failed' ? (
                  <RefreshCw className='w-3.5 h-3.5' />
                ) : (
                  <Package className='w-3.5 h-3.5' />
                )}
                {packInProgress
                  ? 'Generating…'
                  : exportStatus?.status === 'failed'
                    ? 'Retry export'
                    : 'Investor Pack'}
              </button>
            )}
            {bpId && businessPlan && (
              <div className='relative'>
                <button
                  onClick={() => {
                    setShowBPMenu((v) => !v);
                    setRenamingBP(false);
                    setRenameBPValue(businessPlan.title);
                  }}
                  className='inline-flex items-center justify-center bg-bg border border-border-strong hover:bg-bg-subtle text-ink-muted hover:text-ink rounded-sm transition-colors'
                  style={{ width: 28, height: 28 }}
                  title='Business plan settings'
                >
                  {/* A gear, not a pencil: this menu is rename / teaser /
                      discoverability / export / duplicate / delete — plan
                      settings, not an edit action on the content. */}
                  <Settings className='w-3.5 h-3.5' />
                </button>
                {showBPMenu && (
                  <div className='absolute right-0 mt-2 w-64 bg-bg-overlay border border-border rounded-lg shadow-lg z-40 p-2'>
                    {renamingBP ? (
                      <div className='flex items-center gap-1 p-1'>
                        <input
                          type='text'
                          value={renameBPValue}
                          onChange={(e) => setRenameBPValue(e.target.value)}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') handleRenameBP();
                            if (e.key === 'Escape') setRenamingBP(false);
                          }}
                          className='flex-1 px-2 py-1 border rounded text-sm'
                          autoFocus
                        />
                        <button
                          onClick={handleRenameBP}
                          className='p-1 text-success hover:bg-success-soft rounded'
                        >
                          <Check className='w-4 h-4' />
                        </button>
                        <button
                          onClick={() => setRenamingBP(false)}
                          className='p-1 text-ink-subtle hover:bg-bg-muted rounded'
                        >
                          <X className='w-4 h-4' />
                        </button>
                      </div>
                    ) : (
                      <>
                        <button
                          onClick={() => setRenamingBP(true)}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded'
                        >
                          <Pencil className='w-4 h-4' /> Rename plan
                        </button>
                        <div className='my-1 border-t' />
                        {entrepreneurId && bpId && (
                          <BPTeaserEditor
                            entrepreneurId={entrepreneurId}
                            bpId={bpId}
                          />
                        )}
                        <div className='my-1 border-t' />
                        {entrepreneurId && (
                          <EntrepreneurDiscoverableToggle
                            entrepreneurId={entrepreneurId}
                          />
                        )}
                        {/* Investor Pack keeps its primary header button; the
                            idle/stale "Pack · 3d" state is a fact rather than
                            a status, so it lives here instead of permanently
                            occupying the header. */}
                        <div className='my-1 border-t' />
                        {bpId && (
                          <div className='px-3 pt-1 pb-2'>
                            <ExportStatusBadge
                              bpId={bpId}
                              liveStatus={exportStatus}
                              onOpenFolder={(p) => {
                                setShowBPMenu(false);
                                handleOpenExportFolder(p);
                              }}
                              refreshToken={exportRefreshToken}
                            />
                          </div>
                        )}
                        <button
                          onClick={() => {
                            setShowBPMenu(false);
                            handleExport('markdown');
                          }}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded'
                        >
                          <Download className='w-4 h-4' /> Export as Markdown
                        </button>
                        <button
                          onClick={() => {
                            setShowBPMenu(false);
                            handleExport('html');
                          }}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded'
                        >
                          <Download className='w-4 h-4' /> Export as HTML
                        </button>
                        <button
                          onClick={() => {
                            setShowBPMenu(false);
                            handleDuplicateBP();
                          }}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded'
                        >
                          <Copy className='w-4 h-4' /> Duplicate plan
                        </button>
                        <button
                          onClick={() => {
                            setShowBPMenu(false);
                            setShowNewBPForm(true);
                          }}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded'
                        >
                          <Plus className='w-4 h-4' /> New plan
                        </button>
                        <div className='my-1 border-t' />
                        <button
                          onClick={handleDeleteBP}
                          className='w-full flex items-center gap-2 px-3 py-2 text-sm text-left text-danger hover:bg-danger-soft rounded'
                        >
                          <Trash2 className='w-4 h-4' /> Delete plan
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
            {/* View control, not an action — no box, and parked against the
                panel it toggles. "New Plan" used to live here as a second
                filled CTA competing with Investor Pack; creating a plan while
                editing a different one is the wrong context and the home page
                already offers it. */}
            <button
              onClick={() => setChatCollapsed((v) => !v)}
              className='inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors'
              style={{ width: 28, height: 28 }}
              title={chatCollapsed ? 'Show chat' : 'Hide chat'}
            >
              {chatCollapsed ? (
                <PanelRightOpen className='w-4 h-4' />
              ) : (
                <PanelRightClose className='w-4 h-4' />
              )}
            </button>
            <UserMenu />
          </div>
        </header>

        {/* New BP Form Modal */}
        <Dialog
          open={showNewBPForm}
          onOpenChange={setShowNewBPForm}
        >
          <DialogContent className='max-w-md'>
            <DialogHeader>
              <DialogTitle>New Business Plan</DialogTitle>
            </DialogHeader>
            <form onSubmit={handleCreateBP}>
              <input
                type='text'
                value={newBPTitle}
                onChange={(e) => setNewBPTitle(e.target.value)}
                placeholder='Business Plan Title'
                className='w-full px-4 py-2 border rounded-lg mb-4'
                autoFocus
              />
              <div className='flex gap-3'>
                <Button
                  type='button'
                  variant='outline'
                  className='flex-1'
                  onClick={() => setShowNewBPForm(false)}
                >
                  Cancel
                </Button>
                <Button
                  type='submit'
                  disabled={creating}
                  className='flex-1'
                >
                  {creating ? 'Creating...' : 'Create'}
                </Button>
              </div>
            </form>
          </DialogContent>
        </Dialog>

        {/* Conversation History Panel */}
        <Dialog
          open={showConversationList}
          onOpenChange={setShowConversationList}
        >
          <DialogContent className='max-w-lg max-h-[80vh] flex flex-col overflow-hidden'>
            <DialogHeader>
              <DialogTitle>Chat History</DialogTitle>
            </DialogHeader>

            {/* New Conversation Button */}
            <button
              onClick={handleNewConversation}
              className='flex items-center gap-2 px-4 py-3 mb-4 border-2 border-dashed border-border-strong rounded-lg hover:border-accent hover:bg-accent-soft transition-colors'
            >
              <PlusCircle className='w-5 h-5 text-accent' />
              <span className='font-medium'>Start New Conversation</span>
            </button>

            {/* Conversation List */}
            <div className='flex-1 overflow-y-auto space-y-2'>
                {conversations.length === 0 ? (
                  <div className='text-center py-8 text-ink-subtle'>
                    <MessageSquare className='w-12 h-12 mx-auto mb-3 text-ink-faint' />
                    <p>No conversations yet</p>
                    <p className='text-sm'>
                      Start chatting to create your first conversation
                    </p>
                  </div>
                ) : (
                  conversations.map((conv) => (
                    <div
                      key={conv.id}
                      className={`flex items-start gap-3 p-3 rounded-lg border transition-colors ${
                        currentConversationId === conv.id
                          ? 'border-accent bg-accent-soft'
                          : 'border-border hover:border-border-strong hover:bg-bg-subtle'
                      } ${editingConvId === conv.id ? '' : 'cursor-pointer'}`}
                      onClick={() => {
                        if (editingConvId !== conv.id)
                          handleSelectConversation(conv.id);
                      }}
                    >
                      <MessageSquare className='w-5 h-5 text-ink-faint mt-0.5' />
                      <div className='flex-1 min-w-0'>
                        <div className='flex items-center justify-between gap-2'>
                          {editingConvId === conv.id ? (
                            <input
                              type='text'
                              value={editingConvTitle}
                              onChange={(e) =>
                                setEditingConvTitle(e.target.value)
                              }
                              onClick={(e) => e.stopPropagation()}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter')
                                  handleRenameConversation(conv.id);
                                if (e.key === 'Escape') setEditingConvId(null);
                              }}
                              className='flex-1 px-2 py-1 border rounded text-sm'
                              autoFocus
                            />
                          ) : (
                            <h3 className='font-medium text-sm truncate'>
                              {conv.title}
                            </h3>
                          )}
                          <span className='text-xs text-ink-faint ml-2 flex-shrink-0'>
                            {new Date(conv.created_at).toLocaleDateString()}
                          </span>
                        </div>
                        {conv.last_message_preview &&
                          editingConvId !== conv.id && (
                            <p className='text-sm text-ink-subtle truncate mt-1'>
                              {conv.last_message_preview}
                            </p>
                          )}
                        <p className='text-xs text-ink-faint mt-1'>
                          {conv.message_count} messages
                        </p>
                      </div>
                      <div className='flex items-center gap-1'>
                        {editingConvId === conv.id ? (
                          <>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                handleRenameConversation(conv.id);
                              }}
                              className='p-1 text-success hover:bg-success-soft rounded'
                              title='Save'
                            >
                              <Check className='w-4 h-4' />
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingConvId(null);
                              }}
                              className='p-1 text-ink-subtle hover:bg-bg-muted rounded'
                              title='Cancel'
                            >
                              <X className='w-4 h-4' />
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingConvId(conv.id);
                                setEditingConvTitle(conv.title);
                              }}
                              className='p-1 text-ink-faint hover:text-accent transition-colors'
                              title='Rename conversation'
                            >
                              <Pencil className='w-4 h-4' />
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDeleteConversation(conv.id);
                              }}
                              className='p-1 text-ink-faint hover:text-danger transition-colors'
                              title='Delete conversation'
                            >
                              <Trash2 className='w-4 h-4' />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
          </DialogContent>
        </Dialog>

        {/* Content */}
        <div className='flex-1 flex overflow-hidden'>
          {businessPlan ? (
            <>
              {/* Tabs Sidebar */}
              <div className='w-48 md:w-56 lg:w-64 bg-bg-subtle border-r border-border overflow-y-auto flex-shrink-0'>
                <div className='p-4'>
                  <h2 className='tracking-widest-em text-ink-faint mb-3' style={{ fontSize: 10, fontWeight: 600 }}>
                    Sections
                  </h2>
                  <nav className='space-y-0.5'>
                    {businessPlan.tabs?.map((tab) => {
                      const Icon = iconMap[tab.icon || 'FileText'] || FileText;
                      // Count and readiness are two different facts, so they
                      // get two channels. Previously they were conflated into
                      // one glyph (a tinted count pill OR a hollow circle),
                      // which meant "3 cards" and "thin" competed for the same
                      // slot and neither was legible without a legend.
                      const section = readiness.data?.sections.find(
                        (s) => s.slug === tab.slug,
                      );
                      const status = section?.status;
                      const dotClass =
                        status === 'solid'
                          ? 'bg-success'
                          : status === 'thin'
                            ? 'bg-warn'
                            : status === 'missing'
                              ? 'border border-border-strong'
                              : 'bg-transparent';
                      const statusTitle =
                        status === 'solid'
                          ? 'Solid — investor-ready depth'
                          : status === 'thin'
                            ? 'Thin — needs more depth'
                            : status === 'missing'
                              ? 'Missing — not written yet'
                              : undefined;
                      const active = activeTab === tab.slug;
                      return (
                        <button
                          key={tab.id}
                          onClick={() => setActiveTab(tab.slug)}
                          title={statusTitle}
                          className={`relative w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-left transition-colors ${
                            active
                              ? 'bg-accent-soft text-accent-text before:absolute before:left-0 before:top-1.5 before:bottom-1.5 before:w-[2px] before:rounded-full before:bg-accent'
                              : 'hover:bg-bg-muted text-ink-muted'
                          }`}
                        >
                          <Icon className='w-4 h-4 shrink-0' />
                          <span className='text-[13px] font-medium truncate'>
                            {tab.name}
                          </span>
                          <span className='ml-auto flex items-center gap-2 shrink-0'>
                            {/* Unreviewed agent changes in this section. Sits
                                before the card count so the eye lands on the
                                thing that needs a decision first. */}
                            {tabChangeCounts[tab.slug] > 0 && (
                              <span
                                className='inline-flex items-center justify-center rounded-full bg-accent text-white font-mono tabular-nums'
                                style={{
                                  minWidth: 15,
                                  height: 15,
                                  paddingInline: 4,
                                  fontSize: 9.5,
                                  fontWeight: 600,
                                }}
                                title={`${tabChangeCounts[tab.slug]} unreviewed change${
                                  tabChangeCounts[tab.slug] === 1 ? '' : 's'
                                }`}
                              >
                                {tabChangeCounts[tab.slug]}
                              </span>
                            )}
                            {tab.cards.length > 0 && (
                              <span
                                className='font-mono tabular-nums text-ink-faint'
                                style={{ fontSize: 11 }}
                              >
                                {tab.cards.length}
                              </span>
                            )}
                            <span
                              aria-hidden
                              className={`h-1.5 w-1.5 rounded-full ${dotClass}`}
                            />
                          </span>
                        </button>
                      );
                    })}
                  </nav>

                  {/* The dot vocabulary has to be learnable without hovering
                      every item to read a tooltip. */}
                  {readiness.data && (
                    <div
                      className='flex items-center gap-3 text-ink-faint'
                      style={{ fontSize: 10, paddingInline: 12, marginTop: 10 }}
                    >
                      <span className='inline-flex items-center gap-1'>
                        <span className='h-1.5 w-1.5 rounded-full bg-success' /> solid
                      </span>
                      <span className='inline-flex items-center gap-1'>
                        <span className='h-1.5 w-1.5 rounded-full bg-warn' /> thin
                      </span>
                      <span className='inline-flex items-center gap-1'>
                        <span className='h-1.5 w-1.5 rounded-full border border-border-strong' /> missing
                      </span>
                    </div>
                  )}

                  <h2 className='tracking-widest-em text-ink-faint mb-3 mt-7' style={{ fontSize: 10, fontWeight: 600 }}>
                    Workspace
                  </h2>
                  <nav className='space-y-1'>
                    <button
                      onClick={() => setActiveTab('__data_room__')}
                      className={`relative w-full flex items-center gap-2.5 px-3 py-2 rounded-md text-left transition-colors ${
                        activeTab === '__data_room__'
                          ? 'bg-accent-soft text-accent-text before:absolute before:left-0 before:top-1.5 before:bottom-1.5 before:w-[2px] before:rounded-full before:bg-accent'
                          : 'hover:bg-bg-muted text-ink-muted'
                      }`}
                    >
                      <Briefcase className='w-4 h-4 shrink-0' />
                      <span className='text-[13px] font-medium'>Data Room</span>
                    </button>
                  </nav>
                </div>
              </div>

              {/* Tab Content */}
              <div className='flex-1 overflow-y-auto'>
                {activeTab === '__data_room__' ? (
                  <DataRoomPanel
                    bpId={bpId || ''}
                    deepLink={dataRoomLink}
                  />
                ) : (
                  <div className='max-w-5xl mx-auto px-6 py-7'>
                    {entrepreneurId && bpId && (
                      <ReadinessPanel
                        data={readiness.data}
                        loading={readiness.loading}
                        error={readiness.error}
                        onReload={readiness.reload}
                        onSelectSection={(slug) => setActiveTab(slug)}
                        className='mb-8'
                      />
                    )}
                    {/* The one editorial anchor on this screen. The serif is
                        already a house pattern (home greeting, readiness
                        score) — carrying it here ties the workspace to the
                        brand instead of reading as generic admin chrome. */}
                    <header className='mb-6'>
                      <div
                        className='tracking-widest-em text-ink-faint'
                        style={{ fontSize: 10, marginBottom: 6 }}
                      >
                        {businessPlan?.title ?? 'Business plan'}
                      </div>
                      <h2
                        className='hero-display text-ink'
                        style={{ fontSize: 34, margin: 0 }}
                      >
                        {activeTabData?.name || 'Select a section'}
                      </h2>
                      <div className='flex items-center gap-2' style={{ marginTop: 10 }}>
                        <span className='accent-bar' />
                        <span className='text-ink-faint' style={{ fontSize: 11 }}>
                          {activeTabData?.cards?.length
                            ? `${activeTabData.cards.length} card${activeTabData.cards.length === 1 ? '' : 's'}`
                            : 'Empty section'}
                        </span>
                      </div>
                    </header>

                    {/* Turn-level review bar. Individual cards each carry
                        their own Accept/Undo; this is for the common case
                        where one prompt touched several cards at once.
                        Sticky, because the changes it governs can run well
                        past a screen — having to scroll back up to accept
                        what you just read is the wrong way round. */}
                    {pendingChanges.length > 0 && (
                      <div
                        className='sticky z-20 flex items-center gap-3 rounded-lg border border-accent/40 bg-accent-soft mb-5 shadow-md'
                        style={{ padding: '10px 14px', top: 8 }}
                      >
                        <Sparkle className='w-4 h-4 text-accent shrink-0' />
                        <span className='text-ink' style={{ fontSize: 13 }}>
                          <b>
                            {pendingChanges.length} change
                            {pendingChanges.length === 1 ? '' : 's'}
                          </b>{' '}
                          from your co-author
                          {pendingChanges.length > 1 && (
                            <span className='text-ink-muted'>
                              {' '}
                              across{' '}
                              {new Set(pendingChanges.map((c) => c.tab_name)).size}{' '}
                              section
                              {new Set(pendingChanges.map((c) => c.tab_name)).size === 1
                                ? ''
                                : 's'}
                            </span>
                          )}
                        </span>
                        <div className='flex items-center gap-2 ml-auto shrink-0'>
                          <button
                            onClick={handleUndoAll}
                            disabled={bulkReviewing}
                            className='inline-flex items-center gap-1.5 rounded-md bg-bg border border-border-strong text-ink hover:bg-bg-muted disabled:opacity-50 transition-colors'
                            style={{ height: 28, padding: '0 10px', fontSize: 12, fontWeight: 500 }}
                          >
                            Undo all
                          </button>
                          <button
                            onClick={handleAcceptAll}
                            disabled={bulkReviewing}
                            className='inline-flex items-center gap-1.5 rounded-md bg-accent text-white hover:bg-accent-hover disabled:opacity-50 transition-colors'
                            style={{ height: 28, padding: '0 10px', fontSize: 12, fontWeight: 500 }}
                          >
                            <Check className='w-3.5 h-3.5' /> Accept all
                          </button>
                        </div>
                      </div>
                    )}

                    {activeTabData?.cards && activeTabData.cards.length > 0 ? (
                      <div className='grid grid-cols-6 gap-6'>
                        {activeTabData.cards.map((card) => {
                          const colSpan =
                            card.layout === 'third'
                              ? 'col-span-6 md:col-span-2'
                              : card.layout === 'half'
                                ? 'col-span-6 md:col-span-3'
                                : 'col-span-6';
                          const pending = pendingChanges.find(
                            (c) => c.card_id === card.id,
                          );
                          return (
                            <div
                              key={card.id}
                              // A card under review always spans full width —
                              // a side-by-side diff in a third-width column
                              // is unreadable.
                              className={pending ? 'col-span-6' : colSpan}
                            >
                              <CardItem
                                card={card}
                                onChanged={refreshBP}
                                pending={pending}
                                onReviewed={refreshBP}
                              />
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <div className='bg-bg-elev rounded-xl shadow-sm border border-border p-12 text-center'>
                        <FileText className='w-10 h-10 text-ink-faint mx-auto mb-4' />
                        <p
                          className='font-serif-italic text-ink-subtle'
                          style={{ fontSize: 22, margin: 0, marginBottom: 6 }}
                        >
                          Nothing here yet.
                        </p>
                        <p
                          className='text-ink-faint mx-auto'
                          style={{ fontSize: 13, maxWidth: 380, marginBottom: 18 }}
                        >
                          Ask your co-author to draft{' '}
                          {activeTabData?.name
                            ? `“${activeTabData.name}”`
                            : 'this section'}{' '}
                          — it reads your Data Room first.
                        </p>
                        {/* The old empty state said "use the AI assistant" and
                            then gave you no way to do it. */}
                        <button
                          onClick={() => {
                            setChatCollapsed(false);
                            requestAnimationFrame(() => {
                              const input = document.querySelector<HTMLElement>(
                                '.copilotKitInput textarea, .copilotKitInput input',
                              );
                              input?.focus();
                            });
                          }}
                          className='inline-flex items-center gap-2 rounded-md bg-accent text-white hover:bg-accent-hover transition-colors'
                          style={{ height: 34, padding: '0 14px', fontSize: 13, fontWeight: 500 }}
                        >
                          <Sparkle className='w-3.5 h-3.5' />
                          Draft this section
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            </>
          ) : (
            /* No BP Selected */
            <div className='flex-1 flex items-center justify-center'>
              <div className='text-center'>
                <Briefcase className='w-16 h-16 text-ink-faint mx-auto mb-4' />
                <h2 className='text-xl font-semibold text-ink mb-2'>
                  No Business Plan Selected
                </h2>
                <p className='text-ink-subtle mb-6'>
                  Create a new business plan to get started
                </p>
                <button
                  onClick={() => setShowNewBPForm(true)}
                  className='inline-flex items-center gap-2 px-6 py-3 bg-ink text-bg rounded-lg hover:opacity-90'
                >
                  <Plus className='w-5 h-5' />
                  Create Business Plan
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* CopilotKit Chat Sidebar */}
      <div
        className={`h-screen flex flex-col bg-bg-subtle border-l border-border transition-all duration-200 ${
          chatCollapsed
            ? 'w-0 overflow-hidden border-l-0'
            : 'w-full md:w-[400px]'
        }`}
      >
        {/* Header — single line with conversation context, history, new conv. */}
        {(() => {
          const cur = currentConversationId
            ? conversations.find((c) => c.id === currentConversationId)
            : null;
          const primary =
            cur?.title || (businessPlan?.title ?? 'New conversation');
          return (
            <ChatHeader
              context={cur ? null : businessPlan ? 'BP' : null}
              primary={primary}
              actions={
                <>
                  <HeaderIconBtn
                    onClick={() => setShowConversationList(true)}
                    title={`Chat history (${conversations.length})`}
                    badge={conversations.length}
                    icon={<Clock className='w-3.5 h-3.5' />}
                  />
                  <HeaderIconBtn
                    onClick={handleNewConversation}
                    title='New conversation'
                    icon={<PlusCircle className='w-3.5 h-3.5' />}
                  />
                </>
              }
            />
          );
        })()}

        {/* Seeder: injects historical messages INTO CopilotChat's thread so
             the conversation is displayed as ONE scrollable stream, not two panels. */}
        <ChatHistorySeeder
          conversationId={currentConversationId}
          resetToken={conversationKey}
          messages={historicalMessages}
        />

        {/* Chat — unified thread. min-h-0 + overflow-hidden bounds the scroll area.
             Key depends ONLY on bpId — conversation switches are handled by the seeder
             updating the messages context, NOT by remounting CopilotChat (which would
             wipe the seeded state). */}
        <div className='flex-1 min-h-0 overflow-hidden'>
          <SuggestionChips
            context={{
              kind: 'entrepreneur',
              companyOrName:
                entrepreneur?.company || entrepreneur?.name || null,
              bpTitle: businessPlan?.title || null,
            }}
          />
          <CopilotChat
            key={`${bpId || 'no-bp'}`}
            labels={{
              initial:
                historicalMessages.length > 0
                  ? 'Continue the conversation…'
                  : welcomeFor({
                      kind: 'entrepreneur',
                      companyOrName:
                        entrepreneur?.company || entrepreneur?.name || null,
                      bpTitle: businessPlan?.title || null,
                    }),
            }}
            className='h-full'
            onSubmitMessage={() => {
              // Refresh BP data and conversations after each message
              setTimeout(() => {
                refreshBP();
                refreshConversations();
              }, 2000);
            }}
          />
        </div>
      </div>
    </div>
  );
}
