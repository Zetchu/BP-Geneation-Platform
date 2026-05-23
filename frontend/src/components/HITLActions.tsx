/**
 * Human-in-the-Loop Actions for CopilotKit.
 *
 * Registers frontend actions that the agent can call to request
 * user input, approval, or selections. Each action renders interactive
 * UI inside the chat widget and blocks until the user responds.
 */

import { useState } from 'react';
import { useCopilotAction } from '@copilotkit/react-core';

/**
 * Action: ask_user_choice
 *
 * Presents a question with multiple choice options.
 * The agent uses this when it needs the user to pick from a set of options.
 */
function useAskUserChoice() {
  useCopilotAction({
    name: 'ask_user_choice',
    description:
      'Present a question with multiple options for the user to choose from. ' +
      'Use this when you need the user to make a decision between specific options. ' +
      'The user can also type a custom response.',
    parameters: [
      {
        name: 'question',
        type: 'string',
        description: 'The question to ask the user',
        required: true,
      },
      {
        name: 'options',
        type: 'string[]',
        description: 'List of options the user can choose from',
        required: true,
      },
      {
        name: 'context',
        type: 'string',
        description: 'Additional context or explanation to show above the options',
        required: false,
      },
    ],
    renderAndWaitForResponse: ({ args, status, respond }) => {
      const [customInput, setCustomInput] = useState('');

      if (status === 'inProgress') {
        return (
          <div className="my-3 p-4 bg-blue-50 border border-blue-200 rounded-lg animate-pulse">
            <p className="text-sm text-blue-600">Preparing options...</p>
          </div>
        );
      }

      if (status === 'complete') {
        return (
          <div className="my-3 p-4 bg-green-50 border border-green-200 rounded-lg">
            <p className="text-sm text-green-700">Your choice has been recorded.</p>
          </div>
        );
      }

      return (
        <div className="my-3 p-4 bg-white border border-gray-200 rounded-lg shadow-sm space-y-3">
          {args.context && (
            <p className="text-sm text-gray-600">{args.context}</p>
          )}
          <p className="font-medium text-gray-900">{args.question}</p>
          <div className="space-y-2">
            {(args.options || []).map((option: string, i: number) => (
              <button
                key={i}
                onClick={() => respond?.(option)}
                className="w-full text-left px-4 py-2.5 bg-gray-50 hover:bg-blue-50 border border-gray-200 hover:border-blue-300 rounded-lg text-sm text-gray-800 transition-colors"
              >
                <span className="font-medium text-blue-600 mr-2">{i + 1}.</span>
                {option}
              </button>
            ))}
          </div>
          <div className="flex gap-2 pt-1">
            <input
              type="text"
              value={customInput}
              onChange={(e) => setCustomInput(e.target.value)}
              placeholder="Or type a custom response..."
              className="flex-1 px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-blue-300"
              onKeyDown={(e) => {
                if (e.key === 'Enter' && customInput.trim()) {
                  respond?.(customInput.trim());
                }
              }}
            />
            <button
              onClick={() => customInput.trim() && respond?.(customInput.trim())}
              disabled={!customInput.trim()}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              Send
            </button>
          </div>
        </div>
      );
    },
  });
}

/**
 * Action: confirm_action
 *
 * Shows a summary and asks for approval before proceeding.
 * The agent uses this before writing content, modifying financials, etc.
 */
function useConfirmAction() {
  useCopilotAction({
    name: 'confirm_action',
    description:
      'Request user approval before proceeding with an important action. ' +
      'Use this before writing or modifying business plan sections, ' +
      'before generating financials, or before any significant change. ' +
      'Show a clear summary of what you plan to do.',
    parameters: [
      {
        name: 'title',
        type: 'string',
        description: 'Short title describing the action (e.g., "Write Executive Summary")',
        required: true,
      },
      {
        name: 'summary',
        type: 'string',
        description: 'Detailed description of what will be done',
        required: true,
      },
      {
        name: 'details',
        type: 'string[]',
        description: 'Bullet points of key details or changes',
        required: false,
      },
    ],
    renderAndWaitForResponse: ({ args, status, respond }) => {
      const [feedback, setFeedback] = useState('');

      if (status === 'inProgress') {
        return (
          <div className="my-3 p-4 bg-amber-50 border border-amber-200 rounded-lg animate-pulse">
            <p className="text-sm text-amber-600">Preparing action for review...</p>
          </div>
        );
      }

      if (status === 'complete') {
        return (
          <div className="my-3 p-4 bg-green-50 border border-green-200 rounded-lg">
            <p className="text-sm text-green-700">Decision recorded.</p>
          </div>
        );
      }

      return (
        <div className="my-3 p-4 bg-white border border-amber-200 rounded-lg shadow-sm space-y-3">
          <div className="flex items-center gap-2">
            <span className="text-amber-500 text-lg">&#9888;</span>
            <h4 className="font-semibold text-gray-900">{args.title}</h4>
          </div>
          <p className="text-sm text-gray-700">{args.summary}</p>
          {args.details && args.details.length > 0 && (
            <ul className="text-sm text-gray-600 space-y-1 ml-4">
              {args.details.map((detail: string, i: number) => (
                <li key={i} className="list-disc">{detail}</li>
              ))}
            </ul>
          )}
          <div className="flex gap-2 pt-2">
            <button
              onClick={() => respond?.('approved')}
              className="px-4 py-2 bg-green-600 text-white rounded-lg text-sm hover:bg-green-700 transition-colors"
            >
              Approve
            </button>
            <button
              onClick={() => {
                const msg = feedback.trim() || 'Changes requested';
                respond?.(`modify: ${msg}`);
              }}
              className="px-4 py-2 bg-amber-500 text-white rounded-lg text-sm hover:bg-amber-600 transition-colors"
            >
              Modify
            </button>
            <button
              onClick={() => respond?.('rejected')}
              className="px-4 py-2 bg-red-500 text-white rounded-lg text-sm hover:bg-red-600 transition-colors"
            >
              Reject
            </button>
          </div>
          <input
            type="text"
            value={feedback}
            onChange={(e) => setFeedback(e.target.value)}
            placeholder="Optional: specify what to change..."
            className="w-full px-3 py-2 border border-gray-200 rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-amber-300"
          />
        </div>
      );
    },
  });
}

/**
 * Action: confirm_assumptions
 *
 * Presents a table of financial assumptions for user review.
 * The user can approve all, modify specific values, or reject.
 */
function useConfirmAssumptions() {
  useCopilotAction({
    name: 'confirm_assumptions',
    description:
      'Present financial assumptions for user confirmation before building methodology or generating Excel. ' +
      'Show each assumption with its value and source. ' +
      'The user can approve, modify specific values, or reject all.',
    parameters: [
      {
        name: 'title',
        type: 'string',
        description: 'Title (e.g., "Financial Assumptions for GreenTech Solutions")',
        required: true,
      },
      {
        name: 'assumptions',
        type: 'object[]',
        description: 'List of assumptions to confirm',
        required: true,
        attributes: [
          { name: 'name', type: 'string', description: 'Assumption name', required: true },
          { name: 'value', type: 'string', description: 'Assumption value', required: true },
          { name: 'source', type: 'string', description: 'Data source (USER, RESEARCH, ESTIMATED)', required: true },
        ],
      },
    ],
    renderAndWaitForResponse: ({ args, status, respond }) => {
      const [modifications, setModifications] = useState<Record<string, string>>({});

      if (status === 'inProgress') {
        return (
          <div className="my-3 p-4 bg-blue-50 border border-blue-200 rounded-lg animate-pulse">
            <p className="text-sm text-blue-600">Preparing assumptions for review...</p>
          </div>
        );
      }

      if (status === 'complete') {
        return (
          <div className="my-3 p-4 bg-green-50 border border-green-200 rounded-lg">
            <p className="text-sm text-green-700">Assumptions confirmed.</p>
          </div>
        );
      }

      const assumptions = args.assumptions || [];

      return (
        <div className="my-3 p-4 bg-white border border-blue-200 rounded-lg shadow-sm space-y-3">
          <h4 className="font-semibold text-gray-900">{args.title || 'Financial Assumptions'}</h4>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-gray-200">
                  <th className="text-left py-2 pr-3 text-gray-600 font-medium">Assumption</th>
                  <th className="text-left py-2 pr-3 text-gray-600 font-medium">Value</th>
                  <th className="text-left py-2 pr-3 text-gray-600 font-medium">Source</th>
                  <th className="text-left py-2 text-gray-600 font-medium">Your Value</th>
                </tr>
              </thead>
              <tbody>
                {assumptions.map((a: any, i: number) => {
                  const sourceColor =
                    a.source === 'USER' ? 'text-green-600' :
                    a.source === 'RESEARCH' ? 'text-blue-600' :
                    'text-amber-600';
                  return (
                    <tr key={i} className="border-b border-gray-100">
                      <td className="py-2 pr-3 text-gray-800">{a.name}</td>
                      <td className="py-2 pr-3 text-gray-700">{a.value}</td>
                      <td className={`py-2 pr-3 text-xs font-medium ${sourceColor}`}>{a.source}</td>
                      <td className="py-2">
                        <input
                          type="text"
                          placeholder="—"
                          value={modifications[a.name] || ''}
                          onChange={(e) =>
                            setModifications((prev) => ({ ...prev, [a.name]: e.target.value }))
                          }
                          className="w-full px-2 py-1 border border-gray-200 rounded text-sm focus:outline-none focus:ring-1 focus:ring-blue-300"
                        />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <div className="flex gap-2 pt-2">
            <button
              onClick={() => {
                const hasModifications = Object.values(modifications).some((v) => v.trim());
                if (hasModifications) {
                  const mods = Object.entries(modifications)
                    .filter(([, v]) => v.trim())
                    .map(([k, v]) => `${k}: ${v}`)
                    .join(', ');
                  respond?.(`approved with changes: ${mods}`);
                } else {
                  respond?.('approved');
                }
              }}
              className="px-4 py-2 bg-green-600 text-white rounded-lg text-sm hover:bg-green-700 transition-colors"
            >
              {Object.values(modifications).some((v) => v.trim())
                ? 'Approve with Changes'
                : 'Approve All'}
            </button>
            <button
              onClick={() => respond?.('rejected — please ask me for the correct values')}
              className="px-4 py-2 bg-red-500 text-white rounded-lg text-sm hover:bg-red-600 transition-colors"
            >
              Reject
            </button>
          </div>
        </div>
      );
    },
  });
}

/**
 * Mount all HITL actions. Place this component inside CopilotKit provider.
 */
export function HITLActions() {
  useAskUserChoice();
  useConfirmAction();
  useConfirmAssumptions();
  return null; // Hooks only, no visual output
}
