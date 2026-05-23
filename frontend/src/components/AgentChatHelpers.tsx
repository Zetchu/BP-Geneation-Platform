/**
 * AgentChatHelpers — context-aware welcome message + suggestion chips
 * for the CopilotKit chat.
 *
 * Three context variants:
 *   - investor + BP open:  audit · challenge · review · fact-check · memo · transform
 *   - investor home:       search · browse · saved searches · open a BP
 *   - entrepreneur:        draft · refine · research · find local · fact-check · export
 *
 * The welcome message is rendered as the chat's `labels.initial` (markdown).
 * The suggestion chips render as a strip the user can click to seed the
 * input — they use CopilotKit's built-in `useCopilotChatSuggestions` hook.
 */

import { useMemo } from 'react';
import { useCopilotChatSuggestions } from '@copilotkit/react-core';

export type ChatContext =
  | { kind: 'investor-bp'; bpTitle: string; entrepreneurName?: string | null }
  | { kind: 'investor-home'; investorName?: string | null }
  | { kind: 'entrepreneur'; companyOrName?: string | null; bpTitle?: string | null };

interface Suggestion {
  title: string;
  message: string;
}

const SUGGESTIONS_BY_CONTEXT: Record<ChatContext['kind'], Suggestion[]> = {
  'investor-bp': [
    {
      title: 'Audit it',
      message:
        'Run an audit of this BP — score each axis 0–10 and cite the cards you draw from.',
    },
    {
      title: 'Challenge',
      message:
        'Argue the bear case for this BP — find the strongest counter-arguments and hidden assumptions.',
    },
    {
      title: 'Review',
      message:
        'Review this BP as a written document — narrative flow, missing sections, internal contradictions, partner-readability.',
    },
    {
      title: 'Fact-check',
      message:
        'Fact-check the external claims in this BP using web search. Report each claim as verified / disputed / unverifiable with sources.',
    },
    {
      title: 'Draft memo',
      message:
        'Draft a one-page investment memo for this BP — Problem · Market · Solution · Team · Traction · Ask · Risks · Recommendation.',
    },
    {
      title: 'Transform',
      message:
        'Transform this BP into one of my storage templates — pick the most relevant template and methodology and fill it.',
    },
  ],
  'investor-home': [
    {
      title: 'Search BPs',
      message:
        'Search business plans matching: B2B SaaS in MENA, seed-to-Series-A stage.',
    },
    {
      title: 'Browse founders',
      message: 'Show me the most recently active discoverable entrepreneurs.',
    },
    {
      title: 'My follows',
      message: 'List my active follows and any pending requests I should review.',
    },
    {
      title: 'My artefacts',
      message: 'List the artefacts I have produced (memos, scorecards, transforms).',
    },
  ],
  entrepreneur: [
    {
      title: 'Find competitors',
      message:
        'Use search_competitors to find real competitors for my company. Cite the URLs you draw from.',
    },
    {
      title: 'Local competition',
      message:
        'Use search_places_nearby to scan local competition around my address. Then summarise what you found.',
    },
    {
      title: 'Fact-check a claim',
      message:
        'Fact-check this claim against the web: [paste claim here]. Report verified / disputed / unverifiable with sources.',
    },
    {
      title: 'Refine a section',
      message:
        'Read the [section name] tab and propose 3 specific improvements with concrete edits I can approve.',
    },
    {
      title: 'Export Investor Pack',
      message: 'Generate the Investor Pack export (Excel + Word + PDF) for the current BP.',
    },
  ],
};


export function welcomeFor(context: ChatContext): string {
  if (context.kind === 'investor-bp') {
    const who = context.entrepreneurName ? ` by ${context.entrepreneurName}` : '';
    return [
      `Hi — I'm your investor research agent for **${context.bpTitle}**${who}.`,
      '',
      'I can help you with:',
      '- **Audit** — structured 0–10 scoring across 8 axes, line-cited',
      '- **Challenge** — argue the bear case, find hidden assumptions',
      '- **Review** — narrative flow, missing sections, internal contradictions',
      '- **Fact-check** — verify claims against the web (and the founder\'s Data Room)',
      '- **Summarize** — short / medium / long narrative summary',
      '- **Memo** — draft a one-page investment memo',
      '- **Transform** — convert this BP into one of your storage templates',
      '',
      'Try one of the chips below or ask me anything in plain English.',
    ].join('\n');
  }
  if (context.kind === 'investor-home') {
    const who = context.investorName ? `, ${context.investorName.split(' ')[0]}` : '';
    return [
      `Welcome back${who}. I'm your research agent.`,
      '',
      'I can help you:',
      '- **Search** the network — natural-language queries across visible BPs',
      '- **Browse** discoverable entrepreneurs',
      '- **Manage follows** — pending requests, active accesses',
      '- **List artefacts** — every memo, scorecard, and transform you have produced',
      '',
      'Open a specific BP to unlock audit · challenge · review · fact-check · memo · transform.',
    ].join('\n');
  }
  // entrepreneur
  const who = context.companyOrName ? ` for **${context.companyOrName}**` : '';
  return [
    `Hi — I'm your co-author${who}. We're working on each card together — I draft, you approve.`,
    '',
    'I can help you:',
    '- **Draft** any section grounded in your Data Room',
    '- **Refine** an existing card with concrete edits',
    '- **Research competitors** on the live web (cited URLs)',
    '- **Find local competition** physically near your address (Google Places)',
    '- **Fact-check** any claim against the web before it lands in a card',
    '- **Export** the Investor Pack (Excel + Word + PDF)',
    '',
    'Try one of the chips below or just tell me what you want to work on.',
  ].join('\n');
}


/**
 * SuggestionChips — registers chat suggestions with CopilotKit. Renders
 * inline; CopilotKit's chat surface picks them up automatically and
 * shows them as clickable chips above the composer.
 */
export function SuggestionChips({ context }: { context: ChatContext }) {
  const suggestions = useMemo(
    () => SUGGESTIONS_BY_CONTEXT[context.kind] ?? [],
    [context.kind],
  );

  // Hook registers static suggestions for the active CopilotKit instance.
  // It re-runs whenever `suggestions` changes — i.e. when the context
  // kind changes (BP switched, persona switched, etc.).
  useCopilotChatSuggestions(
    {
      // The static-suggestions config — no LLM call, just hardcoded chips.
      suggestions: suggestions.map((s) => ({
        title: s.title,
        message: s.message,
      })),
    },
    [context.kind],
  );

  // No DOM output — CopilotKit renders the chips itself in the chat panel.
  return null;
}
