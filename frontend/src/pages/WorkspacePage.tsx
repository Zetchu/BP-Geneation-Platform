import { useState, useEffect, useCallback } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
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
} from 'lucide-react';
import { MarkdownRenderer } from '../components/MarkdownRenderer';
import { HITLActions } from '../components/HITLActions';
import { DataRoomPanel } from '../components/DataRoomPanel';
import { CardItem } from '../components/CardItem';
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
  createConversation,
  deleteConversation,
  updateConversationTitle,
  generateInvestorPack,
  Entrepreneur,
  BusinessPlan,
  Conversation,
  Message,
} from '../services/api';
import { useWebSocket, ExportStatusPayload } from '../hooks/useWebSocket';
import { toast } from '../components/Toast';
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
  const [loading, setLoading] = useState(true);
  const [showNewBPForm, setShowNewBPForm] = useState(false);
  const [newBPTitle, setNewBPTitle] = useState('');
  const [creating, setCreating] = useState(false);

  // Conversation state — per-BP, never global. Each BP gets its own
  // sessionStorage slot so opening a different BP can never surface the
  // previous BP's conversation in the chat surface.
  const convStorageKey = bpId ? `conversation_id:${bpId}` : null;
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [currentConversationId, setCurrentConversationId] = useState<string | null>(
    convStorageKey ? sessionStorage.getItem(convStorageKey) : null,
  );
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
  const [exportStatus, setExportStatus] = useState<ExportStatusPayload | null>(null);
  const [exportRefreshToken, setExportRefreshToken] = useState(0);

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
    } catch (error) {
      console.error('Failed to refresh BP:', error);
    }
  };

  const handleDataChange = useCallback(
    (entityType: string, entityId: string, data: Record<string, unknown>) => {
      console.log('Data change:', entityType, entityId, data);

      // Auto-refresh BP when cards are updated
      if (entityType === 'card' && bpId) {
        refreshBPInternal();
      }
    },
    [bpId, entrepreneurId]
  );

  const handleAgentAction = useCallback(
    (agentName: string, action: string, data: Record<string, unknown>) => {
      setAgentActivity(`${agentName}: ${action}`);

      // Clear activity indicator after 3 seconds
      setTimeout(() => {
        setAgentActivity(null);
      }, 3000);
    },
    []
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

  const { isConnected: wsConnected, error: wsError } = useWebSocket({
    entrepreneurId,
    businessPlanId: bpId,
    onWorkflowUpdate: handleWorkflowUpdate,
    onDataChange: handleDataChange,
    onAgentAction: handleAgentAction,
    onExportStatus: handleExportStatus,
    onConnect: () => console.log('WebSocket connected'),
    onDisconnect: () => console.log('WebSocket disconnected'),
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
    if (!bpId || !convStorageKey) return;
    const savedConvId = sessionStorage.getItem(convStorageKey);
    if (!savedConvId) return;
    let alive = true;
    (async () => {
      try {
        const convData = await getConversation(savedConvId);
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
  }, [bpId, convStorageKey]);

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
          const bpData = await getBusinessPlanStructure(entrepreneurId, bpId);
          if (!alive) return;
          setBusinessPlan(bpData);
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
  }, [entrepreneurId, bpId, navigate]);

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
      const convs = await getConversations(entrepreneurId);
      setConversations(convs);
    } catch (error) {
      console.error('Failed to refresh conversations:', error);
    }
  };

  const handleNewConversation = async () => {
    if (!entrepreneurId) return;
    try {
      const conv = await createConversation(entrepreneurId);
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
        (m) => m.role === 'user' || (m.role === 'assistant' && m.content)
      );

      setHistoricalMessages(displayMessages);
      setCurrentConversationId(convId);
      setConversationKey((k) => k + 1); // Force CopilotChat refresh

      console.log(`Loaded ${displayMessages.length} messages for conversation ${convId}`);
    } catch (error) {
      console.error('Failed to load conversation:', error);
      setHistoricalMessages([]);
    }
  };

  const handleDeleteConversation = async (convId: string) => {
    if (!confirm('Delete this conversation? This cannot be undone.')) return;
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
            b.id === bpId ? { ...b, title } : b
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

  const handleOpenExportFolder = () => {
    // Navigate the Data Room panel to the Exports folder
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
    if (!confirm(`Delete "${businessPlan?.title}" and all its content? This cannot be undone.`)) return;
    try {
      await deleteBusinessPlan(entrepreneurId, bpId);
      toast.success('Business plan deleted');
      setShowBPMenu(false);
      const remaining = (entrepreneur?.business_plans || []).filter((b) => b.id !== bpId);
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
      <div className="min-h-screen flex items-center justify-center">
        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary"></div>
      </div>
    );
  }

  const activeTabData = businessPlan?.tabs?.find((t) => t.slug === activeTab);

  return (
    <div className="h-screen bg-bg-subtle flex overflow-hidden">
      {/* Register HITL actions for CopilotKit (hooks only, no visual output) */}
      <HITLActions />

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Slim Linear/Vercel-style chrome — breadcrumb + status + actions */}
        <header
          className="bg-bg border-b border-border flex items-center"
          style={{ height: 48, paddingInline: 16, gap: 12, flexShrink: 0 }}
        >
          <button
            onClick={goHome}
            className="inline-flex items-center justify-center text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors shrink-0"
            style={{ width: 28, height: 28 }}
            title="Back"
            aria-label="Back"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="flex items-baseline gap-2 min-w-0">
            <span
              className="text-ink truncate"
              style={{ fontSize: 14, fontWeight: 600, letterSpacing: '-0.005em' }}
            >
              {entrepreneur?.company || entrepreneur?.name}
            </span>
            {entrepreneur?.industry && (
              <span className="text-ink-faint truncate" style={{ fontSize: 11 }}>
                · {entrepreneur.industry}
              </span>
            )}
          </div>

            {/* BP Selector and Status Indicators */}
            <div className="flex items-center gap-2 ml-auto">
              {/* Investor Pack Export status — slim pill matching the chrome */}
              {bpId && (
                <ExportStatusBadge
                  bpId={bpId}
                  liveStatus={exportStatus}
                  onOpenFolder={handleOpenExportFolder}
                  refreshToken={exportRefreshToken}
                />
              )}

              {/* WebSocket Connection Status — compact dot, no label by default */}
              <span
                title={wsConnected ? 'Real-time updates active' : 'Disconnected'}
                className="inline-flex items-center justify-center"
                style={{ width: 22, height: 22 }}
              >
                <span
                  className={`inline-block rounded-full ${
                    wsConnected ? 'bg-success' : 'bg-danger'
                  } ${wsConnected ? '' : 'animate-pulse'}`}
                  style={{ width: 6, height: 6 }}
                  aria-hidden
                />
              </span>

              {/* Agent Activity Indicator — slim pill */}
              {agentActivity && (
                <span
                  className="inline-flex items-center gap-1 rounded-sm border border-info/30 bg-info-soft text-info"
                  style={{
                    height: 26,
                    padding: '0 8px',
                    fontSize: 11.5,
                    fontWeight: 500,
                  }}
                  title={agentActivity}
                >
                  <Activity className="w-3 h-3 animate-pulse-soft" />
                  <span className="truncate" style={{ maxWidth: 140 }}>
                    {agentActivity}
                  </span>
                </span>
              )}

              {/* Workflow Status — slim pill */}
              {workflowStatus && workflowStatus !== 'completed' && (
                <span
                  className="inline-flex items-center gap-1.5 rounded-sm border border-warn/30 bg-warn-soft text-warn"
                  style={{
                    height: 26,
                    padding: '0 8px',
                    fontSize: 11.5,
                    fontWeight: 500,
                  }}
                  title={`Workflow: ${workflowStatus}`}
                >
                  <span
                    className="inline-block rounded-full bg-warn animate-pulse-soft"
                    style={{ width: 6, height: 6 }}
                    aria-hidden
                  />
                  <span className="truncate" style={{ maxWidth: 140 }}>
                    {currentStep || workflowStatus}
                  </span>
                </span>
              )}

              {entrepreneur?.business_plans &&
                entrepreneur.business_plans.length > 0 && (
                  <select
                    value={bpId || ''}
                    onChange={(e) =>
                      e.target.value && handleSelectBP({ id: e.target.value })
                    }
                    className="bg-bg border border-border-strong rounded-sm outline-none focus:border-accent focus:shadow-glow transition-all"
                    style={{ height: 28, padding: '0 8px', fontSize: 12 }}
                  >
                    <option value="">Select Business Plan</option>
                    {entrepreneur.business_plans.map((bp) => (
                      <option key={bp.id} value={bp.id}>
                        {bp.title}
                      </option>
                    ))}
                  </select>
                )}
              {bpId && businessPlan && (
                <BPVisibilitySelector bpId={bpId} />
              )}
              {bpId && businessPlan && (
                <div className="relative">
                  <button
                    onClick={() => {
                      setShowBPMenu((v) => !v);
                      setRenamingBP(false);
                      setRenameBPValue(businessPlan.title);
                    }}
                    className="inline-flex items-center justify-center bg-bg border border-border-strong hover:bg-bg-subtle text-ink-muted hover:text-ink rounded-sm transition-colors"
                    style={{ width: 28, height: 28 }}
                    title="Business plan options"
                  >
                    <Pencil className="w-3.5 h-3.5" />
                  </button>
                  {showBPMenu && (
                    <div className="absolute right-0 mt-2 w-64 bg-white border rounded-lg shadow-lg z-40 p-2">
                      {renamingBP ? (
                        <div className="flex items-center gap-1 p-1">
                          <input
                            type="text"
                            value={renameBPValue}
                            onChange={(e) => setRenameBPValue(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') handleRenameBP();
                              if (e.key === 'Escape') setRenamingBP(false);
                            }}
                            className="flex-1 px-2 py-1 border rounded text-sm"
                            autoFocus
                          />
                          <button
                            onClick={handleRenameBP}
                            className="p-1 text-green-600 hover:bg-green-50 rounded"
                          >
                            <Check className="w-4 h-4" />
                          </button>
                          <button
                            onClick={() => setRenamingBP(false)}
                            className="p-1 text-gray-500 hover:bg-gray-100 rounded"
                          >
                            <X className="w-4 h-4" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <button
                            onClick={() => setRenamingBP(true)}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-50 rounded"
                          >
                            <Pencil className="w-4 h-4" /> Rename plan
                          </button>
                          <div className="my-1 border-t" />
                          {entrepreneurId && bpId && (
                            <BPTeaserEditor
                              entrepreneurId={entrepreneurId}
                              bpId={bpId}
                            />
                          )}
                          <div className="my-1 border-t" />
                          {entrepreneurId && (
                            <EntrepreneurDiscoverableToggle
                              entrepreneurId={entrepreneurId}
                            />
                          )}
                          <div className="my-1 border-t" />
                          <button
                            onClick={() => {
                              setShowBPMenu(false);
                              handleGenerateInvestorPack();
                            }}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-50 rounded font-medium text-primary"
                          >
                            <Package className="w-4 h-4" /> Generate Investor Pack
                            <span className="ml-auto text-[10px] uppercase bg-primary/10 text-primary px-1.5 py-0.5 rounded">
                              Excel · Word · PDF
                            </span>
                          </button>
                          <div className="my-1 border-t" />
                          <button
                            onClick={() => {
                              setShowBPMenu(false);
                              handleExport('markdown');
                            }}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-50 rounded"
                          >
                            <Download className="w-4 h-4" /> Export as Markdown
                          </button>
                          <button
                            onClick={() => {
                              setShowBPMenu(false);
                              handleExport('html');
                            }}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-50 rounded"
                          >
                            <Download className="w-4 h-4" /> Export as HTML
                          </button>
                          <button
                            onClick={() => {
                              setShowBPMenu(false);
                              handleDuplicateBP();
                            }}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-gray-50 rounded"
                          >
                            <Copy className="w-4 h-4" /> Duplicate plan
                          </button>
                          <div className="my-1 border-t" />
                          <button
                            onClick={handleDeleteBP}
                            className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left text-red-600 hover:bg-red-50 rounded"
                          >
                            <Trash2 className="w-4 h-4" /> Delete plan
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </div>
              )}
              <button
                onClick={() => setChatCollapsed((v) => !v)}
                className="inline-flex items-center justify-center bg-bg border border-border-strong hover:bg-bg-subtle text-ink-muted hover:text-ink rounded-sm transition-colors"
                style={{ width: 28, height: 28 }}
                title={chatCollapsed ? 'Show chat' : 'Hide chat'}
              >
                {chatCollapsed ? <PanelRightOpen className="w-3.5 h-3.5" /> : <PanelRightClose className="w-3.5 h-3.5" />}
              </button>
              <button
                onClick={() => setShowNewBPForm(true)}
                className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity"
                style={{ height: 28, padding: '0 10px', fontSize: 12, fontWeight: 500 }}
              >
                <Plus className="w-3 h-3" />
                New Plan
              </button>
              <UserMenu />
            </div>
        </header>

        {/* New BP Form Modal */}
        {showNewBPForm && (
          <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
            <div className="bg-white rounded-xl p-6 w-full max-w-md">
              <h2 className="text-xl font-semibold mb-4">New Business Plan</h2>
              <form onSubmit={handleCreateBP}>
                <input
                  type="text"
                  value={newBPTitle}
                  onChange={(e) => setNewBPTitle(e.target.value)}
                  placeholder="Business Plan Title"
                  className="w-full px-4 py-2 border rounded-lg mb-4"
                  autoFocus
                />
                <div className="flex gap-3">
                  <button
                    type="button"
                    onClick={() => setShowNewBPForm(false)}
                    className="flex-1 px-4 py-2 border rounded-lg"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={creating}
                    className="flex-1 px-4 py-2 bg-primary text-white rounded-lg"
                  >
                    {creating ? 'Creating...' : 'Create'}
                  </button>
                </div>
              </form>
            </div>
          </div>
        )}

        {/* Conversation History Panel */}
        {showConversationList && (
          <div className="fixed inset-0 bg-black/50 flex items-center justify-center z-50">
            <div className="bg-white rounded-xl p-6 w-full max-w-lg max-h-[80vh] overflow-hidden flex flex-col">
              <div className="flex items-center justify-between mb-4">
                <h2 className="text-xl font-semibold">Chat History</h2>
                <button
                  onClick={() => setShowConversationList(false)}
                  className="text-gray-500 hover:text-gray-700"
                >
                  &times;
                </button>
              </div>

              {/* New Conversation Button */}
              <button
                onClick={handleNewConversation}
                className="flex items-center gap-2 px-4 py-3 mb-4 border-2 border-dashed border-gray-300 rounded-lg hover:border-primary hover:bg-primary/5 transition-colors"
              >
                <PlusCircle className="w-5 h-5 text-primary" />
                <span className="font-medium">Start New Conversation</span>
              </button>

              {/* Conversation List */}
              <div className="flex-1 overflow-y-auto space-y-2">
                {conversations.length === 0 ? (
                  <div className="text-center py-8 text-gray-500">
                    <MessageSquare className="w-12 h-12 mx-auto mb-3 text-gray-300" />
                    <p>No conversations yet</p>
                    <p className="text-sm">Start chatting to create your first conversation</p>
                  </div>
                ) : (
                  conversations.map((conv) => (
                    <div
                      key={conv.id}
                      className={`flex items-start gap-3 p-3 rounded-lg border transition-colors ${
                        currentConversationId === conv.id
                          ? 'border-primary bg-primary/5'
                          : 'border-gray-200 hover:border-gray-300 hover:bg-gray-50'
                      } ${editingConvId === conv.id ? '' : 'cursor-pointer'}`}
                      onClick={() => {
                        if (editingConvId !== conv.id) handleSelectConversation(conv.id);
                      }}
                    >
                      <MessageSquare className="w-5 h-5 text-gray-400 mt-0.5" />
                      <div className="flex-1 min-w-0">
                        <div className="flex items-center justify-between gap-2">
                          {editingConvId === conv.id ? (
                            <input
                              type="text"
                              value={editingConvTitle}
                              onChange={(e) => setEditingConvTitle(e.target.value)}
                              onClick={(e) => e.stopPropagation()}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter') handleRenameConversation(conv.id);
                                if (e.key === 'Escape') setEditingConvId(null);
                              }}
                              className="flex-1 px-2 py-1 border rounded text-sm"
                              autoFocus
                            />
                          ) : (
                            <h3 className="font-medium text-sm truncate">{conv.title}</h3>
                          )}
                          <span className="text-xs text-gray-400 ml-2 flex-shrink-0">
                            {new Date(conv.created_at).toLocaleDateString()}
                          </span>
                        </div>
                        {conv.last_message_preview && editingConvId !== conv.id && (
                          <p className="text-sm text-gray-500 truncate mt-1">
                            {conv.last_message_preview}
                          </p>
                        )}
                        <p className="text-xs text-gray-400 mt-1">
                          {conv.message_count} messages
                        </p>
                      </div>
                      <div className="flex items-center gap-1">
                        {editingConvId === conv.id ? (
                          <>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                handleRenameConversation(conv.id);
                              }}
                              className="p-1 text-green-600 hover:bg-green-50 rounded"
                              title="Save"
                            >
                              <Check className="w-4 h-4" />
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                setEditingConvId(null);
                              }}
                              className="p-1 text-gray-500 hover:bg-gray-100 rounded"
                              title="Cancel"
                            >
                              <X className="w-4 h-4" />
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
                              className="p-1 text-gray-400 hover:text-blue-500 transition-colors"
                              title="Rename conversation"
                            >
                              <Pencil className="w-4 h-4" />
                            </button>
                            <button
                              onClick={(e) => {
                                e.stopPropagation();
                                handleDeleteConversation(conv.id);
                              }}
                              className="p-1 text-gray-400 hover:text-red-500 transition-colors"
                              title="Delete conversation"
                            >
                              <Trash2 className="w-4 h-4" />
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            </div>
          </div>
        )}

        {/* Content */}
        <div className="flex-1 flex overflow-hidden">
          {businessPlan ? (
            <>
              {/* Tabs Sidebar */}
              <div className="w-48 md:w-56 lg:w-64 bg-white border-r overflow-y-auto flex-shrink-0">
                <div className="p-4">
                  <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wider mb-3">
                    Sections
                  </h2>
                  <nav className="space-y-1">
                    {businessPlan.tabs?.map((tab) => {
                      const Icon = iconMap[tab.icon || 'FileText'] || FileText;
                      return (
                        <button
                          key={tab.id}
                          onClick={() => setActiveTab(tab.slug)}
                          className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-left transition-colors ${
                            activeTab === tab.slug
                              ? 'bg-primary/10 text-primary'
                              : 'hover:bg-gray-100 text-gray-700'
                          }`}
                        >
                          <Icon className="w-5 h-5" />
                          <span className="text-sm font-medium">{tab.name}</span>
                          {tab.cards.length > 0 && (
                            <span className="ml-auto text-xs bg-gray-200 px-2 py-0.5 rounded-full">
                              {tab.cards.length}
                            </span>
                          )}
                        </button>
                      );
                    })}
                  </nav>

                  <h2 className="text-sm font-semibold text-gray-500 uppercase tracking-wider mb-3 mt-6">
                    Workspace
                  </h2>
                  <nav className="space-y-1">
                    <button
                      onClick={() => setActiveTab('__data_room__')}
                      className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-left transition-colors ${
                        activeTab === '__data_room__'
                          ? 'bg-primary/10 text-primary'
                          : 'hover:bg-gray-100 text-gray-700'
                      }`}
                    >
                      <Briefcase className="w-5 h-5" />
                      <span className="text-sm font-medium">Data Room</span>
                    </button>
                  </nav>

                </div>
              </div>

              {/* Tab Content */}
              <div className="flex-1 overflow-y-auto">
                {activeTab === '__data_room__' ? (
                  <DataRoomPanel bpId={bpId || ''} />
                ) : (
                <div className="max-w-6xl mx-auto p-6">
                  <h2 className="text-2xl font-bold mb-6">
                    {activeTabData?.name || 'Select a section'}
                  </h2>

                  {activeTabData?.cards && activeTabData.cards.length > 0 ? (
                    <div className="grid grid-cols-6 gap-6">
                      {activeTabData.cards.map((card) => {
                        const colSpan = card.layout === 'third' ? 'col-span-6 md:col-span-2'
                                      : card.layout === 'half' ? 'col-span-6 md:col-span-3'
                                      : 'col-span-6';
                        return (
                          <div key={card.id} className={colSpan}>
                            <CardItem card={card} onChanged={refreshBP} />
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <div className="bg-white rounded-xl shadow-sm border p-12 text-center">
                      <FileText className="w-12 h-12 text-gray-300 mx-auto mb-4" />
                      <h3 className="text-lg font-medium text-gray-900 mb-2">
                        No content yet
                      </h3>
                      <p className="text-gray-500 mb-4">
                        Use the AI assistant to generate content for this
                        section.
                      </p>
                    </div>
                  )}
                </div>
                )}
              </div>
            </>
          ) : (
            /* No BP Selected */
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center">
                <Briefcase className="w-16 h-16 text-gray-300 mx-auto mb-4" />
                <h2 className="text-xl font-semibold text-gray-900 mb-2">
                  No Business Plan Selected
                </h2>
                <p className="text-gray-500 mb-6">
                  Create a new business plan to get started
                </p>
                <button
                  onClick={() => setShowNewBPForm(true)}
                  className="inline-flex items-center gap-2 px-6 py-3 bg-primary text-white rounded-lg hover:bg-primary/90"
                >
                  <Plus className="w-5 h-5" />
                  Create Business Plan
                </button>
              </div>
            </div>
          )}
        </div>
      </div>

      {/* CopilotKit Chat Sidebar */}
      <div
        className={`h-screen flex flex-col bg-bg border-l border-border transition-all duration-200 ${
          chatCollapsed ? 'w-0 overflow-hidden border-l-0' : 'w-full md:w-[400px]'
        }`}
      >
        {/* Header — single line with conversation context, history, new conv. */}
        {(() => {
          const cur = currentConversationId
            ? conversations.find((c) => c.id === currentConversationId)
            : null;
          const primary = cur?.title || (businessPlan?.title ?? 'New conversation');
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
                    icon={<Clock className="w-3.5 h-3.5" />}
                  />
                  <HeaderIconBtn
                    onClick={handleNewConversation}
                    title="New conversation"
                    icon={<PlusCircle className="w-3.5 h-3.5" />}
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
        <div className="flex-1 min-h-0 overflow-hidden">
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
            className="h-full"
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
