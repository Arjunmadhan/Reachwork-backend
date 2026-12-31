"""One tenant-scoped context source for Studio, companion and legacy chat API."""
import re
from app.business.routes import profile_result, requirement_result
from .agents import catalog
from .hierarchy import supervisors
from . import tools, google

APP_KNOWLEDGE = '''ReachWork app guide: Business & goals stores business profile and multiple requirements. Mission Studio and the floating companion run tasks with the same AI workforce. AI agents contains 24 specialists; authorized users can teach instructions and reference KB, not create agents. Tools & data contains research integrations and uploaded data. Channels has separate WhatsApp, Telegram, Gmail, templates, recipient-permission and message-composer screens. Approvals reviews exact proposed external actions. Meetings shows meeting proposals and confirmed results. Team & roles is managed by the Admin. Admin creates staff/manager accounts and controls access/password resets. A discovered lead is not a confirmed customer. Discovery and Pipeline contain persisted evidence-backed leads and qualification. Five supervisors coordinate the 24 specialists. Verified WhatsApp/Telegram webhooks and user-triggered Gmail sync can populate the real inbox. Channel messages are pending proposals until explicitly approved. Autonomous messaging, campaigns and sales analytics are not enabled yet. Do not claim these capabilities exist. Google email/calendar require an authorized connection; Gmail inbox sync requires read permission. Owner call reminders are a later phase. Use the available tool catalog for current capabilities.'''

def passages(query, sources, limit=6):
    words = set(re.findall(r'\w{2,}', query.casefold()))
    ranked = []
    for source in sources:
        content = source['content']
        for start in range(0, len(content), 1200):
            text = content[start:start+1500]
            score = sum(min(5, text.casefold().count(word)) for word in words)
            if score: ranked.append({'source': source['source'], 'text': text, 'score': score})
    return sorted(ranked, key=lambda x: x['score'], reverse=True)[:limit]

def build_context(connection, account, chat, query):
    agents = catalog(connection, account['workspace_id'])
    requirements = [requirement_result(row) for row in connection.execute("SELECT * FROM reachwork_auth.customer_requirements WHERE workspace_id=%s AND details->>'status'='Active' ORDER BY updated_at DESC LIMIT 50", (account['workspace_id'],)).fetchall()]
    selected = None
    if chat['requirement_id']:
        row = connection.execute('SELECT * FROM reachwork_auth.customer_requirements WHERE id=%s AND workspace_id=%s', (chat['requirement_id'], account['workspace_id'])).fetchone()
        if not row or row['details']['status'] == 'Archived': raise tools.ToolError('The linked requirement is unavailable. Start a new conversation.')
        selected = requirement_result(row)
    sources = [{'source': a['name']+' approved KB', 'content': a['knowledge']} for a in agents]
    if tools.permitted(account, 'manage_contacts'):
        sources += [{'source': str(row['id'])+' '+row['name'], 'content': row['content']} for row in connection.execute('SELECT id,name,content FROM reachwork_auth.mission_documents WHERE workspace_id=%s ORDER BY created_at DESC LIMIT 100', (account['workspace_id'],)).fetchall()]
    profile = profile_result(connection, account)
    return {'business': profile, 'requirement': selected, 'active_requirements': requirements,
            'previous_proposal': chat['plan'], 'specialist_instructions': agents, 'supervisor_instructions':supervisors(connection,account['workspace_id']),
            'relevant_knowledge': passages(query, sources), 'application_guide': APP_KNOWLEDGE,
            'tools_connected': google.connection_status(account['workspace_id']),
            'permissions': {'role': account['role'], 'grants': account['permissions']}}
