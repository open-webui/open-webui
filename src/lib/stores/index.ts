import {
	CONTROL_LABELS,
	isControlVisible,
	type ControlId,
	type Visibility
} from '$lib/utils/ui-visibility';
import { APP_NAME } from '$lib/constants';
import { type Writable, derived, get, writable } from 'svelte/store';
import type { CommentTarget } from '$lib/apis/comments';
import type { MachineTarget } from '$lib/apis/machines';
import type { Team } from '$lib/apis/teams';
import type { ModelConfig } from '$lib/apis';
import type { Banner } from '$lib/types';
import type { FolderDetails } from './folderStates';
import type { Socket } from 'socket.io-client';
import type { AudioQueue, NotificationSoundStyle } from '$lib/utils/audio';
import type { I18nOverrides } from '$lib/utils/translationDictionary';

import emojiShortCodes from '$lib/emoji-shortcodes.json';
import { isMachine } from '$lib/utils/machines';

// Backend identity and session state
export const WEBUI_NAME = writable(APP_NAME);

export const WEBUI_VERSION = writable(null);
export const WEBUI_DEPLOYMENT_ID = writable(null);

export const config: Writable<Config | undefined> = writable(undefined);
export const user: Writable<SessionUser | undefined> = writable(undefined);

// Electron App
export const isApp = writable(false);
export const appInfo = writable(null);
export const appData = writable(null);

// Frontend
export const MODEL_DOWNLOAD_POOL = writable({});

export const mobile = writable(false);

export const socket: Writable<null | Socket> = writable(null);
export const socketLost: Writable<boolean> = writable(false);

// Runs when a lost connection comes back, not when it is first made.
export const onSocketRestored = (callback: () => void) => {
	let lost = false;
	return socketLost.subscribe((value) => {
		if (lost && !value) callback();
		lost = value;
	});
};

export const activeUserIds: Writable<null | string[]> = writable(null);
export const USAGE_POOL: Writable<null | string[]> = writable(null);

export const theme = writable('system');

export const shortCodesToEmojis = writable(
	Object.entries(emojiShortCodes).reduce((acc, [key, value]) => {
		if (typeof value === 'string') {
			acc[value] = key;
		} else {
			for (const v of value) {
				acc[v] = key;
			}
		}

		return acc;
	}, Object.create(null))
);

export const TTSWorker = writable(null);

export const chatId = writable('');
export const chatTitle = writable('');

type ChannelListItem = {
	id: string;
	type: string | null;
	is_channel_muted: boolean;
	unread_count: number;
	last_message_at: number | null;
	[key: string]: unknown;
};

export const channels = writable<ChannelListItem[]>([]);
export const channelId = writable(null);

export const teams = writable<Team[]>([]);

export {
	chats,
	pinnedChats,
	activity,
	activityMoreWaiting,
	refreshActivity,
	activityView,
	setActivityView,
	activeFolders,
	refreshActiveFolders,
	ACTIVITY_LIMIT
} from './chatList';
export const tags = writable([]);
export const folders = writable([]);

export const selectedFolder = writable<FolderDetails | null>(null);

// null until the first list has loaded; an empty list means there are no models
export const models: Writable<Model[] | null> = writable(null);

export const baseModels = derived(models, ($models) =>
	($models ?? []).filter((model) => !isMachine(model.owned_by))
);

export const knowledge: Writable<null | Document[]> = writable(null);
export const tools = writable(null);
export const skills: Writable<null | any[]> = writable(null);
export const machineSkills: Writable<any[]> = writable([]);
export const functions = writable(null);

export type ImageModel = {
	id: string;
	name: string;
	model: string;
	connection_id: string;
	connection_name: string;
	image_generation: boolean;
	image_edit: boolean;
};
export const imageModels: Writable<null | ImageModel[]> = writable(null);

export type VideoModel = {
	id: string;
	name: string;
	model: string;
	connection_id: string;
	connection_name: string;
};
export const videoModels: Writable<null | VideoModel[]> = writable(null);

export type WorkspaceSection = 'models' | 'knowledge' | 'prompts' | 'skills' | 'tools';
export const adminUserCount: Writable<number | null> = writable(null);
export const adminGroupCount: Writable<number | null> = writable(null);
export const adminLeaderboardCount: Writable<number | null> = writable(null);
export const adminFeedbackCount: Writable<number | null> = writable(null);

export const machines: Writable<any[] | null> = writable(null);

// Persistent Pyodide worker for code interpreter FS
export const pyodideWorker: Writable<Worker | null> = writable(null);

export const banners: Writable<Banner[]> = writable([]);

export const settings: Writable<Settings> = writable({});

// Users who never pinned a model follow the admin default, so changes to it keep reaching them
export const pinnedModels = derived([settings, config], ([$settings, $config]) =>
	$settings?.pinnedModels === undefined
		? ($config?.default_pinned_models ?? '').split(',').filter((id) => id)
		: $settings.pinnedModels
);

// Pins for models the user cannot see are kept in their settings but left out of the sidebar
export const visiblePinnedModels = derived([pinnedModels, models], ([$pinnedModels, $models]) =>
	$pinnedModels.filter((id) =>
		($models ?? []).some((model) => model.id === id && !model.info?.meta?.hidden)
	)
);

export const canUseNotes = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_notes ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true))
);

export const canUseCalendar = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_calendar ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.calendar ?? false))
);

export const canUseAutomations = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_automations ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.automations ?? false))
);

export const canUseFolders = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_folders ?? true) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true))
);

// Tasks live in folders, so they need folders too.
export const canUseTasks = derived(
	[config, canUseFolders],
	([$config, $canUseFolders]) => ($config?.features?.enable_tasks ?? false) && $canUseFolders
);

export const canUseCanvas = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_canvas ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.canvas ?? true))
);

// Home is one grid of widgets in this person's order: what Home itself has, built-in ones and artifacts. Its own are always in the
// list, where all but the message box can be hidden. Ones never placed keep the order Home starts out with.
export const HOME_GREETING = 'greeting';
export const HOME_COMPOSER = 'composer';
export const HOME_ACTIVITY = 'activity';
export const isHomeOwn = (id: string) => [HOME_GREETING, HOME_COMPOSER, HOME_ACTIVITY].includes(id);
/** As tall as what they hold, such as a message being typed, so only their width can be set. */
export const fitsContent = (id: string) => [HOME_GREETING, HOME_COMPOSER].includes(id);
export const homeWidgets = derived(settings, ($settings): HomeWidget[] => {
	// Continue used to be a tile of its own; its folders are now the top of Activity.
	const saved = ($settings?.homeWidgets ?? []).filter(({ id }) => id !== 'continue');
	const unplaced = (...ids: string[]) =>
		ids.filter((id) => !saved.some((widget) => widget.id === id)).map((id) => ({ id }));
	return [...unplaced(HOME_GREETING, HOME_COMPOSER), ...saved, ...unplaced(HOME_ACTIVITY)];
});
/** A new widget goes after the ones already there, ahead of Activity below them. */
export const withHomeWidget = (widgets: HomeWidget[], id: string): HomeWidget[] => {
	const last = widgets.findLastIndex((widget) => widget.id !== HOME_ACTIVITY);
	return widgets.toSpliced(last + 1, 0, { id });
};

export const canUseArtifacts = derived(
	[config, user],
	([$config, $user]) =>
		($config?.features?.enable_artifacts ?? false) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.artifacts ?? true))
);

export const visibleControls = derived(
	[config, user],
	([$config, $user]) =>
		Object.fromEntries(
			(Object.keys(CONTROL_LABELS) as ControlId[]).map((id) => [
				id,
				isControlVisible(id, { config: $config, user: $user })
			])
		) as Record<ControlId, boolean>
);

/** Built-in widgets someone adds to Home. One about a single thing carries its id, as "note:<id>". */
const HOME_BUILTINS = [
	'tasks',
	'calendar',
	'waiting',
	'automation',
	'note',
	'clock',
	'usage'
] as const;
export type HomeBuiltin = (typeof HOME_BUILTINS)[number];
export const homeBuiltinOf = (id: string) =>
	HOME_BUILTINS.find((builtin) => id === builtin || id.startsWith(`${builtin}:`));
/** Names of everything on Home but artifacts, which have their own, and the message box. */
export const homeWidgetLabels = (t: (key: string) => string): Record<string, string> => ({
	[HOME_GREETING]: t('Greeting'),
	[HOME_ACTIVITY]: t('Activity'),
	tasks: t('Tasks'),
	calendar: t('Calendar'),
	waiting: t('Waiting for you'),
	automation: t('Automation'),
	note: t('Note'),
	clock: t('Clock'),
	usage: t('settings.personal.usage.title')
});
/** The ones this person has the features for. */
export const homeBuiltins = derived(
	[canUseTasks, canUseCalendar, canUseAutomations, canUseNotes, visibleControls],
	([$canUseTasks, $canUseCalendar, $canUseAutomations, $canUseNotes, $visibleControls]) => {
		const usable: Record<HomeBuiltin, boolean> = {
			tasks: $canUseTasks,
			calendar: $canUseCalendar,
			waiting: true,
			automation: $canUseAutomations,
			note: $canUseNotes,
			clock: true,
			usage: $visibleControls['settings.usage']
		};
		return HOME_BUILTINS.filter((builtin) => usable[builtin]);
	}
);

export const audioQueue = writable<AudioQueue | null>(null);
export const chatRequestQueues: Writable<
	Record<string, { id: string; prompt: string; files: any[]; error?: string }[]>
> = writable({});

export type ChannelQueuedMessage = {
	id: string;
	prompt: string;
	files: any[];
	user_id: string;
	channel_id: string;
	parent_id: string | null;
	reply_to_message: any;
	sending?: boolean;
	error?: string;
};
export const channelRequestQueues = writable<Record<string, ChannelQueuedMessage[]>>({});

export const sidebarWidth = writable(245);

/** A widget on Home: one of its own, a built-in one or an artifact's id. x is the column it was put in, gap the rows left empty above it, w and h its size once resized, all in grid steps (HomeWidgets.svelte). analog is a clock's face, month whether a calendar shows it. */
export type HomeWidget = {
	id: string;
	x?: number;
	gap?: number;
	w?: number;
	h?: number;
	hidden?: boolean;
	analog?: boolean;
	month?: boolean;
};

export type SettingsModalRequest = {
	tab: string;
	state?: Record<string, unknown> | null;
};

export const showSidebar = writable(false);
export const showSearch = writable(false);
export const showSettings: Writable<boolean | string | SettingsModalRequest> = writable(false);
export const showChangelog = writable(false);

export const showTabs = writable<
	boolean | 'comments' | 'chat' | (CommentTarget & { tab: 'comments'; comment_id?: string })
>(false);
export const showEmbeds = writable(false);
/** A voice call is open in the main chat's floating call window. */
export const voiceCall = writable(false);
export const showFileNav = writable<{
	target: MachineTarget;
	directory: string;
	chatId: string | null;
} | null>(null);
export type FileNavOpenRequest =
	| string
	| {
			path: string;
			page?: number | null;
			target?: MachineTarget;
	  };
export const showFileNavPath: Writable<FileNavOpenRequest | null> = writable(null);
export const showFileNavDir = writable<{
	path: string;
	target: MachineTarget;
} | null>(null);
export const selectedMachineId: Writable<string | null> = writable(null);

export const embed = writable<any>(null);

/** Whether the main chat is temporary, or for a new chat, whether it starts as one. */
export const temporaryChat = writable(false);
export const openEmbeddedChatIds = writable<Set<string>>(new Set());
/** The saved chat whose tab is in front, when it is not the main chat. */
export const activeChatTabId = writable<string | null>(null);
/** A prompt the next new main chat sends. Set only by in-app actions, never from the URL. */
export const newChatPrompt = writable<string | null>(null);
export const chatTabRequest = writable<
	| { parentChatId: string; prompt: string }
	| { folderId: string; chatId?: string; draft?: { prompt: string; taskId: string } }
	| null
>(null);

export type QueryData = {
	query: string;
	files: { name: string; mimeType: string; dataUrl: string }[];
};
export type TetherEvent = { type: 'query'; data: QueryData } | { type: 'voice' };
// The legacy call shortcut is separate from acknowledged Tether events.
export type DesktopEvent =
	| { type: 'call'; handoff?: never }
	| (TetherEvent & {
			handoff: { isCurrent: () => boolean; complete: (error?: string) => void };
	  });
export const desktopEvent: Writable<DesktopEvent | null> = writable(null);

export const isLastActiveTab = writable(true);

export type Model = OpenAIModel | OllamaModel | AgentModel | RouterModel;

export interface AgentModel extends BaseModel {
	owned_by: 'machine' | 'terminal'; // 'terminal' from older servers
	agent: {
		machine_id: string;
		// Built-in ids such as 'codex' or 'claude-code', or 'acp-<id>' for agents configured in Open Terminal.
		provider: string;
		model: string;
	};
}

type BaseModel = {
	id: string;
	name: string;
	info?: ModelConfig;
	connection_name?: string;
	connection_order?: number | null;
	owned_by: 'ollama' | 'openai' | 'router' | 'machine' | 'terminal';
};

export interface OpenAIModel extends BaseModel {
	owned_by: 'openai';
	external: boolean;
	source?: string;
	// Set on the user's own connections, which the server reaches through their Tether.
	owner_id?: string;
	base_url?: string;
}

export interface RouterModel extends BaseModel {
	owned_by: 'router';
	router: true;
}

export interface OllamaModel extends BaseModel {
	owned_by: 'ollama';
	details: OllamaModelDetails;
	size: number;
	description: string;
	model: string;
	modified_at: string;
	digest: string;
	ollama?: {
		name?: string;
		model?: string;
		modified_at: string;
		size?: number;
		digest?: string;
		details?: {
			parent_model?: string;
			format?: string;
			family?: string;
			families?: string[];
			parameter_size?: string;
			quantization_level?: string;
		};
		urls?: number[];
	};
}

type OllamaModelDetails = {
	parent_model: string;
	format: string;
	family: string;
	families: string[] | null;
	parameter_size: string;
	quantization_level: string;
};

/** A section of the user's own in the sidebar's folder list, holding top-level folders. */
export type FolderListSection = {
	id: string;
	name: string;
	folderIds: string[];
};

type Settings = {
	pinnedModels?: string[];
	temporaryChatByDefault?: boolean;
	detectArtifacts?: boolean;
	/** The version of each artifact that may call its tools as this person, by artifact id. */
	artifactTools?: Record<string, string | undefined>;
	/** Home's tiles, in order. */
	homeWidgets?: HomeWidget[];
	showUpdateToast?: boolean;
	showChangelog?: boolean;
	showEmojiInCall?: boolean;
	voiceInterruption?: boolean;
	collapseCodeBlocks?: boolean;
	expandDetails?: boolean;
	collapseIntermediateSteps?: boolean;
	notificationSound?: boolean;
	notificationSoundType?: NotificationSoundStyle;
	notificationSoundAlways?: boolean;
	stylizedPdfExport?: boolean;
	notifications?: any;
	imageCompression?: boolean;
	imageCompressionSize?: any;
	textScale?: number;
	fontFamily?: string | null;
	widescreenMode?: null;
	largeTextAsFile?: boolean;
	promptAutocomplete?: boolean;
	hapticFeedback?: boolean;
	responseAutoCopy?: any;
	richTextInput?: boolean;
	showFormattingToolbar?: boolean;
	showInputSelections?: boolean;
	params?: any;
	userLocation?: any;
	webSearch?: any;
	memory?: boolean;
	autoTags?: boolean;
	autoFollowUps?: boolean;
	splitLargeChunks?(body: any, splitLargeChunks: any): unknown;
	backgroundImageUrl?: string | null;
	landingPageMode?: string;
	iframeSandboxAllowScripts?: boolean;
	iframeSandboxAllowForms?: boolean;
	iframeSandboxAllowSameOrigin?: boolean;
	iframeSandboxAllowDownloads?: boolean;
	scrollOnBranchChange?: boolean;
	scrollOnResponseGeneration?: boolean;
	machineFileDisplay?: 'sidebar' | 'inline';
	terminalFileDisplay?: 'sidebar' | 'inline'; // former name
	chatBubble?: boolean;
	copyFormatted?: boolean;
	models?: string[];
	conversationMode?: boolean;
	speechAutoSend?: boolean;
	responseAutoPlayback?: boolean;
	audio?: AudioSettings;
	showUsername?: boolean;
	notificationEnabled?: boolean;
	highContrastMode?: boolean;
	title?: TitleSettings;
	showChatTitleInTab?: boolean;
	splitLargeDeltas?: boolean;
	chatDirection?: 'LTR' | 'RTL' | 'auto';
	ctrlEnterToSend?: boolean;
	keyboardShortcuts?: boolean;
	chatHoverPreview?: boolean;
	renderMarkdownInPreviews?: boolean;
	renderMarkdownInUserMessages?: boolean;
	renderMarkdownInAssistantMessages?: boolean;
	recentEmojis?: string[];
	pinnedMenuItems?: string[];
	/** Ids of everything pinned to the sidebar, in display order. */
	pinnedOrder?: string[];
	/** The pinned notes' order from before pinnedOrder, read until that is saved. */
	pinnedNotesOrder?: string[];
	/** Sidebar section ids ('pinned', 'teams', 'models', 'channels', 'folders', 'chats') in display order. */
	sidebarSectionOrder?: string[];
	/** Sidebar section ids the user has hidden. */
	sidebarSectionHidden?: string[];
	/** Folder page tab ids ('overview', 'files', 'chats', ...) in display order. */
	folderTabOrder?: string[];
	/** Folder page tab ids the user has hidden. */
	folderTabHidden?: string[];
	/** Folder ids in display order, by parent folder id ('root' for top-level folders and folderSections). */
	folderOrder?: Record<string, string[]>;
	/** Whose top-level folders the sidebar lists. */
	folderOwner?: 'all' | 'yours' | 'shared';
	/** Which machine's top-level folders the sidebar lists: 'all', 'none' or a machine id. */
	folderMachine?: string;
	/** How the sidebar orders folders; 'manual' follows folderOrder. */
	folderSort?: 'manual' | 'name' | 'updated_at' | 'created_at';
	/** How the sidebar groups top-level folders that aren't in a section. */
	folderGroup?: 'none' | 'owner' | 'machine';
	/** The user's own sections of top-level folders; folderOrder.root places them among folders. */
	folderSections?: FolderListSection[];

	defaultUploadContext?: 'full' | 'focused';

	system?: string;
	seed?: number;
	temperature?: string;
	repeat_penalty?: string;
	top_k?: string;
	top_p?: string;
	num_ctx?: string;
	num_batch?: string;
	num_keep?: string;
	options?: ModelOptions;
};

type ModelOptions = {
	stop?: boolean;
};

type AudioSettings = {
	stt?: any;
	tts?: any;
	STTEngine?: string;
	TTSEngine?: string;
	speaker?: string;
	model?: string;
	nonLocalVoices?: boolean;
};

type TitleSettings = {
	auto?: boolean;
	model?: string;
	modelExternal?: string;
	prompt?: string;
};

type Document = {
	collection_name: string;
	filename: string;
	name: string;
	title: string;
};

type Config = {
	// Only sent to admins
	secret_providers?: { label: string; pattern: string }[];
	file?: {
		max_size?: number | null;
		max_count?: number | null;
		full_context?: boolean;
		full_text_threshold?: number;
		full_text_threshold_type?: string;
		image_compression?: { width?: number | null; height?: number | null };
	};
	metadata?: {
		auth_logo_position?: 'center' | 'top-right';
		login_footer?: string;
	};
	audio?: {
		realtime?: { enabled: boolean; model: string; voice: string };
		stt: { engine: string };
		tts: { engine: string; voice: string; split_on: string };
	};
	license_metadata: any;
	user_count?: number;
	status: boolean;
	name: string;
	version?: string;
	default_locale: string;
	i18n?: I18nOverrides;
	default_models: string;
	fallback_default_models?: string | null;
	default_pinned_models?: string | null;
	default_prompt_suggestions: PromptSuggestion[] | null;
	default_prompt_suggestions_i18n?: Record<string, { suggestion_prompts: PromptSuggestion[] }>;
	features: {
		enable_encrypted_channels?: boolean;
		slim?: boolean;
		auth: boolean;
		auth_trusted_header: boolean;
		enable_api_keys: boolean;
		enable_signup: boolean;
		enable_login_form: boolean;
		enable_web_search?: boolean;
		enable_web_search_confirmation?: boolean;
		web_search_confirmation_content?: string;
		enable_google_drive_integration: boolean;
		enable_onedrive_integration: boolean;
		enable_image_generation: boolean;
		enable_video_generation: boolean;
		enable_code_interpreter: boolean;
		enable_admin_export: boolean;
		enable_admin_chat_access: boolean;
		enable_admin_analytics: boolean;
		enable_context_compaction?: boolean;
		enable_tool_permissions?: boolean;
		enable_tool_permissions_auto?: boolean;
		enable_community_sharing: boolean;
		enable_memories: boolean;
		enable_notes?: boolean;
		enable_comments?: boolean;
		enable_notifications?: boolean;
		enable_channels?: boolean;
		enable_teams?: boolean;
		enable_tasks?: boolean;
		enable_canvas?: boolean;
		enable_artifacts?: boolean;
		enable_folders?: boolean;
		enable_user_webhooks?: boolean;
		enable_automations?: boolean;
		enable_automation_webhooks?: boolean;
		enable_calendar?: boolean;
		enable_calendar_subscriptions?: boolean;
		enable_calendar_caldav?: boolean;
		enable_calendar_publishing?: boolean;
		enable_subagents?: boolean;
		enable_skill_lazy_loading?: boolean;
		enable_plugins?: boolean;
		enable_tools?: boolean;
		enable_functions?: boolean;
		enable_tool_servers?: boolean;
		enable_runtimes?: boolean;
		enable_machines?: boolean;
		// The user's own machines, models and tool servers come from their Tether.
		tether?: boolean;
		enable_apps?: boolean;
		enable_autocomplete_generation: boolean;
		enable_title_generation: boolean;
		enable_follow_up_generation: boolean;
		enable_tags_generation: boolean;
		enable_version_update_check: boolean;
		offline_mode: boolean;
		enable_pyodide_file_persistence?: boolean;
		folder_max_file_count?: number;
		websocket_heartbeat_interval?: number | null;
		browser_session_idle_timeout?: number;
	};
	oauth: {
		providers: {
			[key: string]: string;
		};
		auto_redirect?: boolean;
	};
	ui?: {
		default_interface_settings?: Record<string, unknown>;
		visibility?: Visibility;
		pending_user_overlay_title?: string;
		pending_user_overlay_content?: string;
		response_watermark?: string;
		iframe_csp?: string;
	};
};

type PromptSuggestion = {
	content: string;
	title: [string, string];
};

export type SessionUser = {
	expires_at?: number | null;
	permissions: any;
	id: string;
	email: string;
	name: string;
	role: string;
	profile_image_url: string;
	bio?: string | null;
	gender?: string | null;
	date_of_birth?: string | null;
};
