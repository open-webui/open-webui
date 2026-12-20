export type Banner = {
	i18n?: Record<string, { content: string }>;
	id: string;
	type: string;
	title?: string;
	content: string;
	url?: string;
	dismissible?: boolean;
	timestamp: number;
};

export enum TTS_RESPONSE_SPLIT {
	PUNCTUATION = 'punctuation',
	PARAGRAPHS = 'paragraphs',
	NONE = 'none'
}

export type MachineContext = {
	machineId: string | null;
	currentDirectory: string;
	file?: import('$lib/apis/machines').FilesystemFile | null;
};

export type AppLayoutContext = {
	openPageTab?: (tab: { href: string; label: string; inSplit?: boolean }) => void;
	openSessionTab?: (session: {
		kind: 'browser' | 'terminal' | 'desktop';
		machineId: string;
		sessionId?: string;
		url?: string;
		chatId: string;
	}) => void;
	openProfile?: (userId: string) => void;
	runInTerminal?: (command: string) => void;
	initNewChat?: (options?: {
		preserveTabs?: boolean;
		preserveInput?: boolean;
		/** Keeps the note, file or other item beside the chat open beside the new one. */
		keepBeside?: boolean;
		temporary?: boolean;
		url?: URL;
	}) => Promise<void>;
};

/** State of the chat a component is rendered in, so a side chat doesn't read the main chat's. */
export type ChatContext = {
	chatId: typeof import('$lib/stores').chatId;
	models: typeof import('$lib/stores').models;
	temporary: typeof import('$lib/stores').temporaryChat;
	audioQueue: typeof import('$lib/stores').audioQueue;
	submitPrompt?: (prompt: string) => void;
	/** The folder the chat's file panel shows on a machine, if it shows one there. */
	getCurrentDirectory?: (machineId: string | null) => string | undefined;
	/** The item in the pane beside a new chat, sent with its first message unless dismissed. */
	besideItem?: import('svelte/store').Readable<Record<string, any> | null>;
	dismissBesideItem?: () => void;
	/** Attaches an edited image to the composer, ready to send with the change to make. */
	editImage?: (file: object) => void;
	/** Subscribes a mounted message view to direct streaming updates. */
	subscribeMessageUpdate?: (messageId: string, handler: (message: any) => void) => () => void;
};

export type LibraryContext = {
	libraryCounts: import('svelte/store').Writable<{
		notes: number | null;
		canvases: number | null;
		artifacts: number | null;
	}>;
};

export type WorkspaceContext = {
	workspaceCounts: import('svelte/store').Writable<
		Record<import('$lib/stores').WorkspaceSection, number | null>
	>;
};
