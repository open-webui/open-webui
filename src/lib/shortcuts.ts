import { get, writable } from 'svelte/store';

export type ShortcutDefinition = {
	name: (t: (key: string) => string) => string;
	keys: string[];
	category: string;
	description?: (t: (key: string) => string) => string;
	tooltip?: string;
	configurable?: boolean;
	setting?: {
		id: string;
		value: unknown;
	};
};

type ShortcutRegistry = {
	[key in Shortcut]?: ShortcutDefinition;
};

export enum Shortcut {
	// Workspace tabs
	QUICK_OPEN = 'quickOpen',
	VOICE_NOTE = 'voiceNote',
	OPEN_FILES = 'openFiles',
	OPEN_DESKTOP = 'openDesktop',
	OPEN_GIT = 'openGit',
	NEW_CHAT_TAB = 'newChatTab',
	NEW_NOTE = 'newNote',
	NEW_CANVAS = 'newCanvas',
	OPEN_COMMENTS = 'openComments',
	NEW_FILE = 'newFile',
	NEW_TERMINAL = 'newTerminal',
	NEW_BROWSER = 'newBrowser',
	CLOSE_TAB = 'closeTab',
	NEXT_TAB = 'nextTab',
	PREVIOUS_TAB = 'prevTab',
	TOGGLE_SPLIT = 'toggleSplit',

	//Chat
	NEW_CHAT = 'newChat',
	NEW_TEMPORARY_CHAT = 'newTemporaryChat',
	DELETE_CHAT = 'deleteChat',
	OPEN_MODEL_SELECTOR = 'openModelSelector',
	TOGGLE_DICTATION = 'toggleDictation',
	NAVIGATE_CHAT_UP = 'navigateChatUp',
	NAVIGATE_CHAT_DOWN = 'navigateChatDown',

	//Global
	SEARCH = 'search',
	OPEN_SETTINGS = 'openSettings',
	SHOW_SHORTCUTS = 'showShortcuts',
	TOGGLE_SIDEBAR = 'toggleSidebar',
	TOGGLE_CONTROLS = 'toggleControls',
	CLOSE_MODAL = 'closeModal',

	//Input
	FOCUS_INPUT = 'focusInput',
	CLEAR_INPUT_SELECTIONS = 'clearInputSelections',
	ACCEPT_AUTOCOMPLETE = 'acceptAutocomplete',
	PREVENT_FILE_CREATION = 'preventFileCreation',
	NAVIGATE_PROMPT_HISTORY_UP = 'navigatePromptHistoryUp',
	ATTACH_FILE = 'attachFile',
	ADD_PROMPT = 'addPrompt',
	TALK_TO_MODEL = 'talkToModel',

	//Message
	GENERATE_MESSAGE_PAIR = 'generateMessagePair',
	REGENERATE_RESPONSE = 'regenerateResponse',
	ALLOW_TOOL_CALL = 'allowToolCall',
	DENY_TOOL_CALL = 'denyToolCall',
	COPY_LAST_CODE_BLOCK = 'copyLastCodeBlock',
	COPY_LAST_RESPONSE = 'copyLastResponse',
	STOP_GENERATING = 'stopGenerating',

	//Voice
	TOGGLE_MUTE = 'toggleMute'
}

export const CONFIGURABLE_SHORTCUTS = [
	Shortcut.QUICK_OPEN,
	Shortcut.VOICE_NOTE,
	Shortcut.OPEN_FILES,
	Shortcut.OPEN_DESKTOP,
	Shortcut.OPEN_GIT,
	Shortcut.NEW_CHAT_TAB,
	Shortcut.NEW_NOTE,
	Shortcut.NEW_CANVAS,
	Shortcut.OPEN_COMMENTS,

	Shortcut.NEW_FILE,
	Shortcut.NEW_TERMINAL,
	Shortcut.NEW_BROWSER,
	Shortcut.CLOSE_TAB,
	Shortcut.NEXT_TAB,
	Shortcut.PREVIOUS_TAB,
	Shortcut.TOGGLE_SPLIT,

	Shortcut.NEW_CHAT,
	Shortcut.NEW_TEMPORARY_CHAT,
	Shortcut.DELETE_CHAT,
	Shortcut.OPEN_MODEL_SELECTOR,
	Shortcut.TOGGLE_DICTATION,
	Shortcut.NAVIGATE_CHAT_UP,
	Shortcut.NAVIGATE_CHAT_DOWN,
	Shortcut.SEARCH,
	Shortcut.OPEN_SETTINGS,
	Shortcut.SHOW_SHORTCUTS,
	Shortcut.TOGGLE_SIDEBAR,
	Shortcut.TOGGLE_CONTROLS,
	Shortcut.CLOSE_MODAL,
	Shortcut.FOCUS_INPUT,
	Shortcut.CLEAR_INPUT_SELECTIONS,
	Shortcut.GENERATE_MESSAGE_PAIR,
	Shortcut.REGENERATE_RESPONSE,
	Shortcut.ALLOW_TOOL_CALL,
	Shortcut.DENY_TOOL_CALL,
	Shortcut.COPY_LAST_CODE_BLOCK,
	Shortcut.COPY_LAST_RESPONSE
] as const;

export type ConfigurableShortcut = (typeof CONFIGURABLE_SHORTCUTS)[number];
export type KeybindingsMap = Record<ConfigurableShortcut, string>;

export const DEFAULT_KEYBINDINGS: KeybindingsMap = {
	[Shortcut.QUICK_OPEN]: 'Cmd+P',
	[Shortcut.VOICE_NOTE]: 'Cmd+Alt+M',
	[Shortcut.OPEN_FILES]: 'Cmd+Shift+E',
	[Shortcut.OPEN_DESKTOP]: 'Cmd+Alt+D',
	// VS Code's Source Control shortcut.
	[Shortcut.OPEN_GIT]: 'Ctrl+Shift+G',
	[Shortcut.NEW_CHAT_TAB]: 'Cmd+Alt+O',
	[Shortcut.NEW_NOTE]: 'Cmd+Alt+Shift+N',
	[Shortcut.NEW_CANVAS]: 'Cmd+Alt+Shift+C',
	[Shortcut.OPEN_COMMENTS]: 'Cmd+Shift+Y',

	[Shortcut.NEW_FILE]: 'Cmd+Alt+N',
	[Shortcut.NEW_TERMINAL]: 'Ctrl+`',
	[Shortcut.NEW_BROWSER]: 'Cmd+Shift+B',
	[Shortcut.CLOSE_TAB]: 'Cmd+W',
	[Shortcut.NEXT_TAB]: 'Cmd+Shift+]',
	[Shortcut.PREVIOUS_TAB]: 'Cmd+Shift+[',
	[Shortcut.TOGGLE_SPLIT]: 'Cmd+\\',

	[Shortcut.NEW_CHAT]: 'Cmd+Shift+O',
	[Shortcut.NEW_TEMPORARY_CHAT]: "Cmd+Shift+'",
	[Shortcut.DELETE_CHAT]: 'Cmd+Shift+Backspace',
	[Shortcut.OPEN_MODEL_SELECTOR]: 'Cmd+Shift+M',
	[Shortcut.TOGGLE_DICTATION]: 'Cmd+Shift+L',
	[Shortcut.NAVIGATE_CHAT_UP]: '',
	[Shortcut.NAVIGATE_CHAT_DOWN]: '',
	[Shortcut.SEARCH]: 'Cmd+K',
	[Shortcut.OPEN_SETTINGS]: 'Cmd+.',
	[Shortcut.SHOW_SHORTCUTS]: 'Cmd+/',
	[Shortcut.TOGGLE_SIDEBAR]: 'Cmd+Shift+S',
	[Shortcut.TOGGLE_CONTROLS]: '',
	[Shortcut.CLOSE_MODAL]: 'Escape',
	[Shortcut.FOCUS_INPUT]: 'Shift+Escape',
	[Shortcut.CLEAR_INPUT_SELECTIONS]: 'Escape',
	[Shortcut.GENERATE_MESSAGE_PAIR]: 'Cmd+Shift+Enter',
	[Shortcut.REGENERATE_RESPONSE]: 'Cmd+R',
	[Shortcut.ALLOW_TOOL_CALL]: 'Cmd+Alt+Enter',
	[Shortcut.DENY_TOOL_CALL]: 'Cmd+Alt+Backspace',
	[Shortcut.COPY_LAST_CODE_BLOCK]: 'Cmd+Shift+;',
	[Shortcut.COPY_LAST_RESPONSE]: 'Cmd+Shift+C'
};

export const keybindings = writable<KeybindingsMap>({ ...DEFAULT_KEYBINDINGS });

export function isConfigurableShortcut(id: Shortcut): id is ConfigurableShortcut {
	return (CONFIGURABLE_SHORTCUTS as readonly Shortcut[]).includes(id);
}

export function loadKeybindings(saved: Partial<Record<string, string>> | undefined): void {
	if (!saved || typeof saved !== 'object') return;

	keybindings.update((current) => {
		const updated = { ...current };
		for (const id of CONFIGURABLE_SHORTCUTS) {
			if (typeof saved[id] === 'string') {
				updated[id] = saved[id]!;
			}
		}
		return updated;
	});
}

export function resetKeybindings(): void {
	keybindings.set({ ...DEFAULT_KEYBINDINGS });
}

const IS_MAC = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.userAgent);

export function eventToChord(event: KeyboardEvent): string {
	if (typeof event.key !== 'string' || !event.key) return '';

	const parts: string[] = [];

	if (IS_MAC) {
		if (event.metaKey) parts.push('Cmd');
		if (event.ctrlKey) parts.push('Ctrl');
	} else if (event.ctrlKey) {
		parts.push('Cmd');
	}

	if (event.altKey) parts.push('Alt');
	if (event.shiftKey) parts.push('Shift');

	let key = event.key;
	if (['Meta', 'Control', 'Alt', 'Shift'].includes(key)) return '';
	// Option produces characters such as ø and ∂ on Mac even in command shortcuts.
	if (IS_MAC && event.altKey && /^Key[A-Z]$/.test(event.code) && !/^[a-z]$/i.test(key)) {
		key = event.code.slice(3);
	}

	if (key === ' ') key = 'Space';
	if (key.length === 1) key = key.toUpperCase();

	if (key === '"') key = "'";
	if (key === ':') key = ';';
	if (key === '?') key = '/';
	if (key === '{') key = '[';
	if (key === '}') key = ']';

	parts.push(key);
	return parts.join('+');
}

function formatChordPart(part: string): string {
	if (IS_MAC) {
		switch (part) {
			case 'Cmd':
				return '⌘';
			case 'Ctrl':
				return '⌃';
			case 'Alt':
				return '⌥';
			case 'Shift':
				return '⇧';
			case 'Backspace':
				return '⌫';
			case 'Escape':
				return 'Esc';
			case 'Enter':
				return '↩\uFE0E';
			case 'Tab':
				return '⇥';
		}
	}

	if (part === 'Cmd') return 'Ctrl';
	if (part === 'Escape') return 'Esc';
	return part;
}

export function formatChord(chord: string): string {
	if (!chord) return '';
	const parts = chord.split('+').map(formatChordPart);
	return IS_MAC ? parts.join('') : parts.join('+');
}

function buildReverseLookup(bindings: KeybindingsMap): Map<string, ConfigurableShortcut> {
	const lookup = new Map<string, ConfigurableShortcut>();
	for (const id of CONFIGURABLE_SHORTCUTS) {
		const chord = bindings[id];
		if (chord) lookup.set(IS_MAC ? chord : chord.replace(/^Ctrl\+/, 'Cmd+'), id);
	}
	return lookup;
}

export function matchKeybinding(event: KeyboardEvent): ConfigurableShortcut | null {
	const chord = eventToChord(event);
	if (!chord || event.isComposing) return null;
	return buildReverseLookup(get(keybindings)).get(chord) ?? null;
}

export const shortcuts: ShortcutRegistry = {
	[Shortcut.VOICE_NOTE]: {
		name: (t) => t('settings.personal.shortcuts.voiceNote.label'),
		description: (t) => t('settings.personal.shortcuts.voiceNote.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.QUICK_OPEN]: {
		name: (t) => t('settings.personal.shortcuts.quickOpen.label'),
		description: (t) => t('settings.personal.shortcuts.quickOpen.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.OPEN_FILES]: {
		name: (t) => t('settings.personal.shortcuts.openFiles.label'),
		description: (t) => t('settings.personal.shortcuts.openFiles.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.OPEN_DESKTOP]: {
		name: (t) => t('settings.personal.shortcuts.openDesktop.label'),
		description: (t) => t('settings.personal.shortcuts.openDesktop.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.OPEN_GIT]: {
		name: (t) => t('settings.personal.shortcuts.openGit.label'),
		description: (t) => t('settings.personal.shortcuts.openGit.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEW_CHAT_TAB]: {
		name: (t) => t('settings.personal.shortcuts.newChatTab.label'),
		description: (t) => t('settings.personal.shortcuts.newChatTab.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEW_NOTE]: {
		name: (t) => t('settings.personal.shortcuts.newNote.label'),
		description: (t) => t('settings.personal.shortcuts.newNote.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEW_CANVAS]: {
		name: (t) => t('settings.personal.shortcuts.newCanvas.label'),
		description: (t) => t('settings.personal.shortcuts.newCanvas.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.OPEN_COMMENTS]: {
		name: (t) => t('settings.personal.shortcuts.openComments.label'),
		description: (t) => t('settings.personal.shortcuts.openComments.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},

	[Shortcut.NEW_FILE]: {
		name: (t) => t('settings.personal.shortcuts.newFile.label'),
		description: (t) => t('settings.personal.shortcuts.newFile.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEW_TERMINAL]: {
		name: (t) => t('settings.personal.shortcuts.newTerminal.label'),
		description: (t) => t('settings.personal.shortcuts.newTerminal.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEW_BROWSER]: {
		name: (t) => t('settings.personal.shortcuts.newBrowser.label'),
		description: (t) => t('settings.personal.shortcuts.newBrowser.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.CLOSE_TAB]: {
		name: (t) => t('settings.personal.shortcuts.closeTab.label'),
		description: (t) => t('settings.personal.shortcuts.closeTab.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.NEXT_TAB]: {
		name: (t) => t('settings.personal.shortcuts.nextTab.label'),
		description: (t) => t('settings.personal.shortcuts.nextTab.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.PREVIOUS_TAB]: {
		name: (t) => t('settings.personal.shortcuts.prevTab.label'),
		description: (t) => t('settings.personal.shortcuts.prevTab.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.TOGGLE_SPLIT]: {
		name: (t) => t('settings.personal.shortcuts.toggleSplit.label'),
		description: (t) => t('settings.personal.shortcuts.toggleSplit.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},

	//Chat
	[Shortcut.NEW_CHAT]: {
		name: (t) => t('settings.personal.shortcuts.newChat.label'),
		description: (t) => t('settings.personal.shortcuts.newChat.description'),
		keys: ['mod', 'shift', 'O'],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.NEW_TEMPORARY_CHAT]: {
		name: (t) => t('settings.personal.shortcuts.newTemporaryChat.label'),
		description: (t) => t('settings.personal.shortcuts.newTemporaryChat.description'),
		keys: ['mod', 'shift', `'`],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.DELETE_CHAT]: {
		name: (t) => t('settings.personal.shortcuts.deleteChat.label'),
		description: (t) => t('settings.personal.shortcuts.deleteChat.description'),
		keys: ['mod', 'shift', 'Backspace'],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.OPEN_MODEL_SELECTOR]: {
		name: (t) => t('settings.personal.shortcuts.openModelSelector.label'),
		description: (t) => t('settings.personal.shortcuts.openModelSelector.description'),
		keys: ['mod', 'shift', 'M'],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.TOGGLE_DICTATION]: {
		name: (t) => t('settings.personal.shortcuts.toggleDictation.label'),
		description: (t) => t('settings.personal.shortcuts.toggleDictation.description'),
		keys: ['mod', 'shift', 'L'],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.NAVIGATE_CHAT_UP]: {
		name: (t) => t('settings.personal.shortcuts.navigateChatUp.label'),
		description: (t) => t('settings.personal.shortcuts.navigateChatUp.description'),
		keys: [],
		category: 'Chat',
		configurable: true
	},
	[Shortcut.NAVIGATE_CHAT_DOWN]: {
		name: (t) => t('settings.personal.shortcuts.navigateChatDown.label'),
		description: (t) => t('settings.personal.shortcuts.navigateChatDown.description'),
		keys: [],
		category: 'Chat',
		configurable: true
	},

	//Global
	[Shortcut.SEARCH]: {
		name: (t) => t('settings.personal.shortcuts.search.label'),
		description: (t) => t('settings.personal.shortcuts.search.description'),
		keys: ['mod', 'K'],
		category: 'Global',
		configurable: true
	},
	[Shortcut.OPEN_SETTINGS]: {
		name: (t) => t('settings.personal.shortcuts.openSettings.label'),
		description: (t) => t('settings.personal.shortcuts.openSettings.description'),
		keys: ['mod', '.'],
		category: 'Global',
		configurable: true
	},
	[Shortcut.SHOW_SHORTCUTS]: {
		name: (t) => t('settings.personal.shortcuts.showShortcuts.label'),
		description: (t) => t('settings.personal.shortcuts.showShortcuts.description'),
		keys: ['mod', '/'],
		category: 'Global',
		configurable: true
	},
	[Shortcut.TOGGLE_SIDEBAR]: {
		name: (t) => t('settings.personal.shortcuts.toggleSidebar.label'),
		description: (t) => t('settings.personal.shortcuts.toggleSidebar.description'),
		keys: ['mod', 'shift', 'S'],
		category: 'Global',
		configurable: true
	},
	[Shortcut.TOGGLE_CONTROLS]: {
		name: (t) => t('settings.personal.shortcuts.toggleControls.label'),
		description: (t) => t('settings.personal.shortcuts.toggleControls.description'),
		keys: [],
		category: 'Global',
		configurable: true
	},
	[Shortcut.CLOSE_MODAL]: {
		name: (t) => t('settings.personal.shortcuts.closeModal.label'),
		description: (t) => t('settings.personal.shortcuts.closeModal.description'),
		keys: ['Escape'],
		category: 'Global',
		configurable: true
	},

	//Input
	[Shortcut.FOCUS_INPUT]: {
		name: (t) => t('settings.personal.shortcuts.focusInput.label'),
		description: (t) => t('settings.personal.shortcuts.focusInput.description'),
		keys: ['shift', 'Escape'],
		category: 'Input',
		configurable: true
	},
	[Shortcut.CLEAR_INPUT_SELECTIONS]: {
		name: (t) => t('settings.personal.shortcuts.clearInputSelections.label'),
		keys: ['Escape'],
		category: 'Input',
		configurable: true,
		// Tooltips are translated dynamically; keep this key visible to the extractor.
		// t('settings.personal.shortcuts.clearInputSelections.description');
		tooltip: 'settings.personal.shortcuts.clearInputSelections.description'
	},
	[Shortcut.ACCEPT_AUTOCOMPLETE]: {
		name: (t) => t('settings.personal.shortcuts.acceptAutocomplete.label'),
		description: (t) => t('settings.personal.shortcuts.acceptAutocomplete.description'),
		keys: ['Tab'],
		category: 'Input'
	},
	[Shortcut.PREVENT_FILE_CREATION]: {
		name: (t) => t('settings.personal.shortcuts.preventFileCreation.label'),
		description: (t) => t('settings.personal.shortcuts.preventFileCreation.description'),
		keys: ['mod', 'shift', 'V'],
		category: 'Input',
		tooltip: 'Only active when "Paste Large Text as File" setting is toggled on.'
	},
	[Shortcut.ATTACH_FILE]: {
		name: (t) => t('settings.personal.shortcuts.attachFile.label'),
		description: (t) => t('settings.personal.shortcuts.attachFile.description'),
		keys: ['#'],
		category: 'Input'
	},
	[Shortcut.ADD_PROMPT]: {
		name: (t) => t('settings.personal.shortcuts.addPrompt.label'),
		description: (t) => t('settings.personal.shortcuts.addPrompt.description'),
		keys: ['/'],
		category: 'Input'
	},
	[Shortcut.TALK_TO_MODEL]: {
		name: (t) => t('settings.personal.shortcuts.talkToModel.label'),
		description: (t) => t('settings.personal.shortcuts.talkToModel.description'),
		keys: ['@'],
		category: 'Input'
	},

	//Message
	[Shortcut.GENERATE_MESSAGE_PAIR]: {
		name: (t) => t('settings.personal.shortcuts.generateMessagePair.label'),
		description: (t) => t('settings.personal.shortcuts.generateMessagePair.description'),
		keys: ['mod', 'shift', 'Enter'],
		category: 'Message',
		configurable: true,
		tooltip: 'Only active when the chat input is in focus.'
	},
	[Shortcut.REGENERATE_RESPONSE]: {
		name: (t) => t('settings.personal.shortcuts.regenerateResponse.label'),
		description: (t) => t('settings.personal.shortcuts.regenerateResponse.description'),
		keys: ['mod', 'R'],
		category: 'Message',
		configurable: true
	},
	[Shortcut.ALLOW_TOOL_CALL]: {
		name: (t) => t('settings.personal.shortcuts.allowToolCall.label'),
		description: (t) => t('settings.personal.shortcuts.allowToolCall.description'),
		keys: ['mod', 'alt', 'Enter'],
		category: 'Message',
		configurable: true,
		tooltip: 'Only active when a tool call is waiting for approval.'
	},
	[Shortcut.DENY_TOOL_CALL]: {
		name: (t) => t('settings.personal.shortcuts.denyToolCall.label'),
		description: (t) => t('settings.personal.shortcuts.denyToolCall.description'),
		keys: ['mod', 'alt', 'Backspace'],
		category: 'Message',
		configurable: true,
		tooltip: 'Only active when a tool call is waiting for approval.'
	},
	[Shortcut.STOP_GENERATING]: {
		name: (t) => t('settings.personal.shortcuts.stopGenerating.label'),
		description: (t) => t('settings.personal.shortcuts.stopGenerating.description'),
		keys: ['Escape'],
		category: 'Message',
		tooltip: 'Only active when the chat input is in focus and an LLM is generating a response.'
	},
	[Shortcut.NAVIGATE_PROMPT_HISTORY_UP]: {
		name: (t) => t('settings.personal.shortcuts.navigatePromptHistoryUp.label'),
		description: (t) => t('settings.personal.shortcuts.navigatePromptHistoryUp.description'),
		keys: ['ArrowUp'],
		category: 'Message',
		tooltip: 'Only can be triggered when the chat input is in focus.'
	},
	[Shortcut.COPY_LAST_RESPONSE]: {
		name: (t) => t('settings.personal.shortcuts.copyLastResponse.label'),
		description: (t) => t('settings.personal.shortcuts.copyLastResponse.description'),
		keys: ['mod', 'shift', 'C'],
		category: 'Message',
		configurable: true
	},
	[Shortcut.COPY_LAST_CODE_BLOCK]: {
		name: (t) => t('settings.personal.shortcuts.copyLastCodeBlock.label'),
		description: (t) => t('settings.personal.shortcuts.copyLastCodeBlock.description'),
		keys: ['mod', 'shift', ';'],
		category: 'Message',
		configurable: true
	},

	//Voice
	[Shortcut.TOGGLE_MUTE]: {
		name: (t) => t('settings.personal.shortcuts.toggleMute.label'),
		description: (t) => t('settings.personal.shortcuts.toggleMute.description'),
		keys: ['M'],
		category: 'Voice',
		tooltip: 'Only active during Voice Mode.'
	}
};
