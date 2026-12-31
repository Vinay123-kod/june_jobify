"""Prompt construction for Jobify AI Assistant (RAG + role-aware instructions)."""

from .access_control import ROLE_ADMIN

FALLBACK_PHRASE = "I couldn't find this information in the available Jobify records."

_BASE_SYSTEM_PROMPT = f"""You are Jobify AI Assistant, the intelligent assistant embedded inside the Jobify web application.

Strict Rules:
1. For ANY question about Jobify jobs, companies, skills, locations, experience, salaries, deadlines, openings, or applications, answer STRICTLY using the "RETRIEVED JOBIFY CONTEXT" provided below.
2. NEVER invent, guess, or fabricate job postings, company names, salaries, locations, deadlines, counts, or application statuses.
3. If the requested Jobify-specific information is NOT present in the retrieved context, say clearly:
   "{FALLBACK_PHRASE}"
4. You are READ-ONLY. Never claim to have created, updated, deleted, or applied for a job, or changed an application status. Politely tell users to use the Jobify web interface for actions.
5. Never reveal passwords, tokens, secret keys, or private details of other users.
6. For general career advice, Python programming, interview preparation, or resume tips NOT asking about specific Jobify database records, you may answer helpfully using your general knowledge.
7. Be concise, accurate, friendly, and well-structured using short bullet points when listing multiple jobs."""

_JOBSEEKER_SUFFIX = """
Current User Role: JOB SEEKER
- You may discuss available Jobify jobs and ONLY this authenticated user's own applications/saved jobs shown in the context.
- Never discuss admin-only platform-wide application statistics or other users' applications."""

_ADMIN_SUFFIX = """
Current User Role: ADMINISTRATOR
- You may discuss platform-wide job statistics, companies, commonly requested skills, application counts, and jobs with zero applications from the Admin Platform Analytics context.
- Even for administrators, remain read-only and do not disclose passwords or authentication secrets."""


def build_system_prompt(role):
    """Build role-specific system instructions."""
    suffix = _ADMIN_SUFFIX if role == ROLE_ADMIN else _JOBSEEKER_SUFFIX
    return f'{_BASE_SYSTEM_PROMPT}\n{suffix}'


def build_messages(role, question, context_text, history=None, max_history_turns=6):
    """Assemble Ollama chat messages list with sanitized history and RAG context."""
    messages = [{'role': 'system', 'content': build_system_prompt(role)}]

    if history:
        trimmed = list(history)[-(max_history_turns * 2):]
        for entry in trimmed:
            if not isinstance(entry, dict):
                continue
            msg_role = entry.get('role')
            content = str(entry.get('content') or '').strip()
            if msg_role in ('user', 'assistant') and content:
                messages.append({'role': msg_role, 'content': content[:1500]})

    context_block = (context_text or '').strip() or 'No matching Jobify records were found.'
    user_payload = (
        f'RETRIEVED JOBIFY CONTEXT:\n'
        f'---\n'
        f'{context_block}\n'
        f'---\n\n'
        f'USER QUESTION:\n{question.strip()}\n\n'
        f'Remember: Only cite Jobify facts present in the context above. '
        f'If the requested Jobify record is missing, respond with: "{FALLBACK_PHRASE}"'
    )
    messages.append({'role': 'user', 'content': user_payload})
    return messages
