// Fixed labels for Open WebUI's own builtin tools, used when the model wrote none.
// Each t() call is a literal key so the i18n parser picks it up.
// A manage_ tool has a label per method; its plain one shows until the method is known.

import { isMachineRef } from '$lib/utils/machines';

type Translate = (key: string) => string;
type Labels = [running: string, done: string, failed: string];

// These come from the machine, not from Open WebUI.
const MACHINE_TOOLS = ['display_file', 'manage_browser', 'manage_terminal', 'manage_desktop'];

const labels = (t: Translate, name: string): Labels | null => {
	switch (name) {
		// Images and video
		case 'generate_image':
			return [t('Generating image'), t('Generated image'), t('Failed to generate image')];
		case 'generate_video':
			return [t('Generating video'), t('Generated video'), t('Failed to generate video')];

		// Web and code
		case 'search_web':
			return [t('Searching the web'), t('Searched the web'), t('Failed to search the web')];
		case 'fetch_url':
			return [t('Reading web page'), t('Read web page'), t('Failed to read web page')];
		case 'execute_code':
			return [t('Running code'), t('Ran code'), t('Failed to run code')];
		case 'run_program':
			return [t('Running program'), t('Ran program'), t('Failed to run program')];

		// Time
		case 'get_current_timestamp':
			return [t('Checking the time'), t('Checked the time'), t('Failed to check the time')];
		case 'timer':
			return [t('Setting timer'), t('Set timer'), t('Failed to set timer')];

		// Memory
		case 'search_memories':
			return [t('Searching memories'), t('Searched memories'), t('Failed to search memories')];
		case 'list_memories':
			return [t('Listing memories'), t('Listed memories'), t('Failed to list memories')];
		case 'list_memory_paths':
			return [
				t('Listing memory paths'),
				t('Listed memory paths'),
				t('Failed to list memory paths')
			];
		case 'read_memory_path':
			return [t('Reading memories'), t('Read memories'), t('Failed to read memories')];
		case 'update_memory':
			return [t('Updating memories'), t('Updated memories'), t('Failed to update memories')];

		// Chats and users
		case 'search_chats':
			return [t('Searching chats'), t('Searched chats'), t('Failed to search chats')];
		case 'view_chat':
			return [t('Reading chat'), t('Read chat'), t('Failed to read chat')];
		case 'send_message':
			return [t('Sending message'), t('Sent message'), t('Failed to send message')];
		case 'search_users':
			return [t('Searching users'), t('Searched users'), t('Failed to search users')];

		// Notes
		case 'search_notes':
			return [t('Searching notes'), t('Searched notes'), t('Failed to search notes')];
		case 'view_note':
		case 'manage_note.view':
			return [t('Reading note'), t('Read note'), t('Failed to read note')];
		case 'manage_note.create':
			return [t('Creating note'), t('Created note'), t('Failed to create note')];
		case 'manage_note.update':
			return [t('Updating note'), t('Updated note'), t('Failed to update note')];
		case 'manage_note':
			return [t('Managing note'), t('Managed note'), t('Failed to manage note')];

		// Canvas
		case 'search_canvases':
			return [t('Searching canvases'), t('Searched canvases'), t('Failed to search canvases')];
		case 'manage_canvas.view':
			return [t('Reading canvas'), t('Read canvas'), t('Failed to read canvas')];
		case 'manage_canvas.screenshot':
			return [
				t('Taking canvas screenshot'),
				t('Took canvas screenshot'),
				t('Failed to take canvas screenshot')
			];
		case 'manage_canvas.create':
			return [t('Creating canvas'), t('Created canvas'), t('Failed to create canvas')];
		case 'manage_canvas.update':
			return [t('Updating canvas'), t('Updated canvas'), t('Failed to update canvas')];
		case 'manage_canvas.delete':
			return [t('Deleting canvas'), t('Deleted canvas'), t('Failed to delete canvas')];
		case 'manage_canvas':
			return [t('Managing canvas'), t('Managed canvas'), t('Failed to manage canvas')];
		// Artifacts
		case 'search_artifacts':
			return [t('Searching artifacts'), t('Searched artifacts'), t('Failed to search artifacts')];
		case 'manage_artifact.view':
			return [t('Reading artifact'), t('Read artifact'), t('Failed to read artifact')];
		case 'manage_artifact.create':
			return [t('Creating artifact'), t('Created artifact'), t('Failed to create artifact')];
		case 'manage_artifact.update':
			return [t('Updating artifact'), t('Updated artifact'), t('Failed to update artifact')];
		case 'manage_artifact.delete':
			return [t('Deleting artifact'), t('Deleted artifact'), t('Failed to delete artifact')];
		case 'manage_artifact':
			return [t('Managing artifact'), t('Managed artifact'), t('Failed to manage artifact')];

		// Knowledge
		case 'list_knowledge':
			return [t('Listing knowledge'), t('Listed knowledge'), t('Failed to list knowledge')];
		case 'search_knowledge_bases':
			return [
				t('Searching knowledge bases'),
				t('Searched knowledge bases'),
				t('Failed to search knowledge bases')
			];
		case 'query_knowledge_bases':
		case 'query_knowledge_files':
		case 'grep_knowledge_files':
			return [t('Searching knowledge'), t('Searched knowledge'), t('Failed to search knowledge')];
		case 'search_knowledge_files':
			return [
				t('Searching knowledge files'),
				t('Searched knowledge files'),
				t('Failed to search knowledge files')
			];
		case 'kb_exec':
			return [t('Browsing knowledge'), t('Browsed knowledge'), t('Failed to browse knowledge')];

		// Files
		case 'list_chat_files':
			return [t('Listing chat files'), t('Listed chat files'), t('Failed to list chat files')];
		case 'query_chat_files':
		case 'grep_chat_files':
			return [
				t('Searching chat files'),
				t('Searched chat files'),
				t('Failed to search chat files')
			];
		case 'view_file':
			return [t('Reading file'), t('Read file'), t('Failed to read file')];
		case 'display_file':
			return [t('Showing file'), t('Showed file'), t('Failed to show file')];

		// Machine tabs
		case 'manage_browser.view':
			return [t('Reading browser tab'), t('Read browser tab'), t('Failed to read browser tab')];
		case 'manage_browser.screenshot':
			return [
				t('Taking browser screenshot'),
				t('Took browser screenshot'),
				t('Failed to take browser screenshot')
			];
		case 'manage_browser.create':
			return [t('Opening browser tab'), t('Opened browser tab'), t('Failed to open browser tab')];
		case 'manage_browser.update':
			return [t('Using browser'), t('Used browser'), t('Failed to use browser')];
		case 'manage_browser.delete':
			return [t('Closing browser tab'), t('Closed browser tab'), t('Failed to close browser tab')];
		case 'manage_browser':
			return [t('Managing browser'), t('Managed browser'), t('Failed to manage browser')];
		case 'manage_terminal.view':
			return [t('Reading terminal'), t('Read terminal'), t('Failed to read terminal')];
		case 'manage_terminal.create':
			return [t('Opening terminal'), t('Opened terminal'), t('Failed to open terminal')];
		case 'manage_terminal.update':
			return [t('Using terminal'), t('Used terminal'), t('Failed to use terminal')];
		case 'manage_terminal.delete':
			return [t('Closing terminal'), t('Closed terminal'), t('Failed to close terminal')];
		case 'manage_terminal':
			return [t('Managing terminal'), t('Managed terminal'), t('Failed to manage terminal')];
		case 'manage_desktop.screenshot':
			return [
				t('Taking desktop screenshot'),
				t('Took desktop screenshot'),
				t('Failed to take desktop screenshot')
			];
		case 'manage_desktop.update':
			return [t('Using desktop'), t('Used desktop'), t('Failed to use desktop')];
		case 'manage_desktop':
			return [t('Managing desktop'), t('Managed desktop'), t('Failed to manage desktop')];

		// Channels
		case 'search_channels':
			return [t('Searching channels'), t('Searched channels'), t('Failed to search channels')];
		case 'search_channel_messages':
			return [
				t('Searching channel messages'),
				t('Searched channel messages'),
				t('Failed to search channel messages')
			];
		case 'view_channel_message':
			return [t('Reading message'), t('Read message'), t('Failed to read message')];

		// Notifications
		case 'notify':
			return [t('Sending notification'), t('Sent notification'), t('Failed to send notification')];

		// To-dos
		case 'write_todos':
			return [t('Updating to-dos'), t('Updated to-dos'), t('Failed to update to-dos')];

		// Tasks
		case 'search_tasks':
			return [t('Searching tasks'), t('Searched tasks'), t('Failed to search tasks')];
		case 'manage_task.view':
			return [t('Reading task'), t('Read task'), t('Failed to read task')];
		case 'manage_task.create':
			return [t('Creating task'), t('Created task'), t('Failed to create task')];
		case 'manage_task.update':
			return [t('Updating task'), t('Updated task'), t('Failed to update task')];
		case 'manage_task':
			return [t('Managing task'), t('Managed task'), t('Failed to manage task')];

		// Automations
		case 'manage_automation.view':
			return [t('Reading automation'), t('Read automation'), t('Failed to read automation')];
		case 'manage_automation.create':
			return [t('Creating automation'), t('Created automation'), t('Failed to create automation')];
		case 'manage_automation.update':
			return [t('Updating automation'), t('Updated automation'), t('Failed to update automation')];
		case 'manage_automation.delete':
			return [t('Deleting automation'), t('Deleted automation'), t('Failed to delete automation')];
		case 'manage_automation':
			return [t('Managing automation'), t('Managed automation'), t('Failed to manage automation')];
		case 'list_automations':
			return [t('Listing automations'), t('Listed automations'), t('Failed to list automations')];

		// Calendar
		case 'list_calendars':
			return [t('Listing calendars'), t('Listed calendars'), t('Failed to list calendars')];
		case 'search_calendar_events':
			return [t('Searching calendar'), t('Searched calendar'), t('Failed to search calendar')];
		case 'manage_calendar_event.create':
			return [t('Creating event'), t('Created event'), t('Failed to create event')];
		case 'manage_calendar_event.update':
			return [t('Updating event'), t('Updated event'), t('Failed to update event')];
		case 'manage_calendar_event.delete':
			return [t('Deleting event'), t('Deleted event'), t('Failed to delete event')];
		case 'manage_calendar_event':
			return [t('Managing event'), t('Managed event'), t('Failed to manage event')];

		// Skills and tools
		case 'view_skill':
		case 'read_skill_file':
			return [t('Reading skill'), t('Read skill'), t('Failed to read skill')];
		case 'grep_skill_files':
			return [t('Searching skill'), t('Searched skill'), t('Failed to search skill')];
		case 'update_skill_files':
			return [t('Updating skill'), t('Updated skill'), t('Failed to update skill')];
		case 'create_skill':
			return [t('Creating skill'), t('Created skill'), t('Failed to create skill')];
		case 'manage_tool.view':
			return [t('Reading tool'), t('Read tool'), t('Failed to read tool')];
		case 'manage_tool.create':
			return [t('Creating tool'), t('Created tool'), t('Failed to create tool')];
		case 'manage_tool.update':
			return [t('Updating tool'), t('Updated tool'), t('Failed to update tool')];
		case 'manage_tool':
			return [t('Managing tool'), t('Managed tool'), t('Failed to manage tool')];

		// Models
		case 'manage_model.view':
			return [t('Reading model'), t('Read model'), t('Failed to read model')];
		case 'manage_model.create':
			return [t('Creating model'), t('Created model'), t('Failed to create model')];
		case 'manage_model.update':
			return [t('Updating model'), t('Updated model'), t('Failed to update model')];
		case 'manage_model':
			return [t('Managing model'), t('Managed model'), t('Failed to manage model')];
	}
	return null;
};

/**
 * The label for a tool call: a fixed failure label for builtins, else the model's label,
 * else the builtin's fixed label. Empty when there is none, so callers fall back to the name.
 */
export function toolCallLabel(
	attributes:
		| {
				name?: string;
				tool_id?: string;
				method?: string;
				display_label?: string;
				running_label?: string;
		  }
		| undefined,
	done: boolean,
	failed: boolean,
	t: Translate
): string {
	const name = attributes?.name ?? '';
	const toolId = attributes?.tool_id;
	const fixed =
		toolId === `builtin:${name}` || (MACHINE_TOOLS.includes(name) && isMachineRef(toolId))
			? (labels(t, `${name}.${attributes?.method}`) ?? labels(t, name))
			: null;
	return (
		(failed && fixed?.[2]) ||
		(done ? attributes?.display_label : attributes?.running_label) ||
		fixed?.[done ? 1 : 0] ||
		''
	);
}
