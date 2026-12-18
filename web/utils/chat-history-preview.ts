import type { IChatDialogueMessageSchema } from '@/types/chat';
import { decodeHistoryAnswer } from '@/utils/react-agent-final';

export const TASK_HISTORY_UPDATED_EVENT = 'neu-bi:task-history-updated';

export interface ChatHistoryPreview {
  question: string;
  reply: string;
}

export function questionPreview(text: string): string {
  return text.replace(/^(?:\[(?:Database|Knowledge):[^\]]*\]\s*)+/i, '').trim() || text.trim();
}

function replyPreview(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^[\s#>*-]+/gm, '')
    .replace(/\*\*|__|`/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Summarize the most recent question and its own visible reply. */
export function getChatHistoryPreview(messages: IChatDialogueMessageSchema[]): ChatHistoryPreview {
  let question = '';
  let reply = '';
  for (const message of messages) {
    if (message.role === 'human') {
      question = questionPreview(message.context || '');
      reply = '';
    } else if (message.role === 'view' && question) {
      reply = replyPreview(decodeHistoryAnswer(message.context).content);
    }
  }
  return { question: question.slice(0, 200), reply: reply.slice(0, 300) };
}
