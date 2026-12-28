import { getAccessToken } from '$lib/stores/session';
import type { Writable } from 'svelte/store';
import { toast } from 'svelte-sonner';
import { updateChatById } from '$lib/apis/chats';
import { isSavedChatId } from '$lib/utils/chatId';

// Select a chat's machine at once, saving it to the chat in the background.
export const selectMachine = (
	selectedMachineId: Pick<Writable<string | null>, 'set'>,
	id: string | null,
	chatId: string | null
) => {
	selectedMachineId.set(id);
	// New chats start on the last pick.
	if (id) localStorage.selectedMachineId = id;
	else delete localStorage.selectedMachineId;
	if (isSavedChatId(chatId))
		updateChatById(getAccessToken(), chatId!, { machine_id: id, working_directory: '' }).catch(
			(error) => toast.error(String(error))
		);
};

/** The last picked machine for a new chat, or null while it is unavailable. The pick stays saved for when it returns. */
export const getSavedMachineId = (machines: { id: string }[] | null): string | null => {
	const id = localStorage.selectedMachineId;
	return id && (!machines || machines.some((machine) => machine.id === id)) ? id : null;
};

// Machines were called terminals, and saved data and older servers can still use the old names.
// Write the new names and read both:
//   machine_id / machineId    ← terminal_id / terminalId
//   owned_by / skill source   'machine' ← 'terminal'
//   skill and tool ids        'machine:' ← 'terminal:'
//   settings machineFileDisplay ← terminalFileDisplay
//   events 'machine:*' ← 'terminal:*'

type Dict = Record<string, any> | null | undefined;

/** A present current key wins, even when empty, so clearing a machine is not undone by a stale old key. */
export const machineIdOf = (data: Dict): string | undefined =>
	(data ? ('machine_id' in data ? data.machine_id : data.terminal_id) : undefined) || undefined;

export const metaMachineIdOf = (meta: Dict): string | undefined =>
	(meta ? ('machineId' in meta ? meta.machineId : meta.terminalId) : undefined) || undefined;

/** The machine's own home isn't known to the page, so this shortens the usual ones to ~. */
export const shortenHome = (path: string): string =>
	path.replace(/^(\/(home|Users)\/[^/]+|\/root)(?=\/|$)/, '~');

export const isMachine = (value: unknown): boolean => value === 'machine' || value === 'terminal';

/** For a model missing from the list: agent ids (agent:<machine>:<provider>:<model>) read as provider/model, as discovery names them. */
export const modelNameFromId = (id: string): string =>
	id.startsWith('agent:') ? id.split(':').slice(2).join('/') : id;

export const isMachineRef = (id: unknown): id is string =>
	typeof id === 'string' && (id.startsWith('machine:') || id.startsWith('terminal:'));

/** Returns the object with a former terminalId moved onto machineId (saved panel tabs). */
export const normalizeMetaMachineId = <T extends Dict>(data: T): T => {
	if (data && 'terminalId' in data) {
		const { terminalId, ...rest } = data as Record<string, any>;
		return { machineId: terminalId, ...rest } as unknown as T;
	}
	return data;
};

/** Saved chat views name the selected machine selectedTerminalId. */
export const normalizeViewMachineId = <T extends Dict>(state: T): T => {
	if (state && 'selectedTerminalId' in state) {
		const { selectedTerminalId, ...rest } = state as Record<string, any>;
		return { selectedMachineId: selectedTerminalId, ...rest } as unknown as T;
	}
	return state;
};

/** Machine events were sent as terminal:*. Returns the event name without either prefix. */
export const machineEventName = (type: string): string | null =>
	isMachineRef(type) ? type.slice(type.indexOf(':') + 1) : null;
