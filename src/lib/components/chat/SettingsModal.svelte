<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { canUseNotificationTargets } from '$lib/utils/settings-access';
	import { CONTROL_LABELS } from '$lib/utils/ui-visibility';
	import english from '$lib/i18n/locales/en-US/translation.json';
	import {
		buildSettingsSearchIndex,
		searchSettingsTabs,
		type SettingsTab
	} from '$lib/utils/settings-search';
	import { browser } from '$app/environment';
	import { beforeNavigate } from '$app/navigation';
	import { getContext, onMount, tick } from 'svelte';
	import type { Writable } from 'svelte/store';
	import { toast } from 'svelte-sonner';
	import {
		config,
		mobile,
		settings,
		sidebarWidth,
		user,
		visibleControls,
		WEBUI_NAME
	} from '$lib/stores';
	import type { SettingsModalRequest } from '$lib/stores';
	import { getUserSettings, updateUserSettings } from '$lib/apis/users';
	import { getBackendConfig } from '$lib/apis';

	import Modal from '../common/Modal.svelte';
	import Search from '../icons/Search.svelte';
	import ChevronRight from '../icons/ChevronRight.svelte';
	import ShieldCheck from '../icons/ShieldCheck.svelte';
	import AdjustmentsHorizontalOutline from '../icons/AdjustmentsHorizontalOutline.svelte';
	import UserCircleAlt from '../icons/UserCircleAlt.svelte';
	import SoundHigh from '../icons/SoundHigh.svelte';
	import InfoCircle from '../icons/InfoCircle.svelte';
	import Face from '../icons/Face.svelte';
	import AppNotification from '../icons/AppNotification.svelte';
	import Archive from '../icons/Archive.svelte';
	import ChevronLeft from '../icons/ChevronLeft.svelte';
	import KeyCommand from '../icons/KeyCommand.svelte';
	import StatUp from '../icons/StatUp.svelte';
	import AdminTabIcon from '$lib/components/admin/Settings/AdminTabIcon.svelte';

	const i18n: Writable<any> = getContext('i18n');

	export let show: boolean | string | SettingsModalRequest = false;
	// Called with the open tab whenever it changes, so the page address can follow it.
	export let onTabChange: (tab: string) => void = () => {};
	let modalShow = false;
	// The layout mounts this on first open, already open; showing the dialog only once mounted
	// lets its opening animation play then too.
	let mounted = false;
	onMount(() => {
		mounted = true;
	});
	let lastShow: boolean | string | SettingsModalRequest = false;
	let tabState: Record<string, unknown> | null = null;
	let personalUiSettings: Record<string, any> = {};

	const mergeUiSettings = (defaults: Record<string, any>, userSettings: Record<string, any>) => {
		const merged = { ...defaults };
		for (const [key, value] of Object.entries(userSettings)) {
			const defaultValue = merged[key];
			merged[key] =
				defaultValue &&
				value &&
				typeof defaultValue === 'object' &&
				typeof value === 'object' &&
				!Array.isArray(defaultValue) &&
				!Array.isArray(value)
					? mergeUiSettings(defaultValue, value)
					: value;
		}
		return merged;
	};

	const loadPersonalUiSettings = async () => {
		const userSettings = await getUserSettings(getAccessToken(), true).catch((error) => {
			console.error(error);
			return null;
		});
		personalUiSettings =
			userSettings?.ui && typeof userSettings.ui === 'object' && !Array.isArray(userSettings.ui)
				? userSettings.ui
				: {};
	};

	$: if (show !== lastShow) {
		lastShow = show;
		search = '';
		showSearch = false;
		if (show && typeof show === 'object') {
			selectedTab = show.tab;
			tabState = show.state ?? null;
			show = true;
			lastShow = true;
			modalShow = true;
			loadPersonalUiSettings();
		} else if (typeof show === 'string') {
			selectedTab = show;
			show = true;
			lastShow = true;
			modalShow = true;
			loadPersonalUiSettings();
		} else {
			modalShow = show;
			if (show) {
				loadPersonalUiSettings();
			}
			if (!show) {
				selectedTab = 'general';
				tabState = null;
			}
		}
	}

	$: if (!modalShow && show !== false) {
		show = false;
		search = '';
		showSearch = false;
		lastShow = false;
		selectedTab = 'general';
		tabState = null;
	}

	const isAdminTab = (tabId: string) => tabId.startsWith('admin:');
	const adminTabSegment = (tabId: string) => tabId.replace('admin:', '');
	const adminTabPanelId = (tabId: string) => `tab-${tabId.replace(':', '-')}`;
	let personalSettingGroups: Record<string, string> = {};
	let adminSettingGroups: Record<string, string> = {};

	// $i18n.t('Basics')
	// $i18n.t('Experience')
	// $i18n.t('Account')
	// $i18n.t('Preferences')
	$: personalSettingGroups = {
		general: $i18n.t('Personal'),
		audio: $i18n.t('Personal'),
		shortcuts: $i18n.t('Personal'),
		account: $i18n.t('Personal'),
		personalization: $i18n.t('Personal'),
		notifications: $i18n.t('Personal'),
		archived_chats: $i18n.t('Data'),
		data_controls: $i18n.t('Data'),
		usage: $i18n.t('Data'),
		about: $i18n.t('Data')
	};
	// $i18n.t('Quality')
	// $i18n.t('Services')
	$: adminSettingGroups = {
		'admin:general': $i18n.t('System'),
		'admin:features': $i18n.t('System'),
		'admin:system-model': $i18n.t('System'),
		'admin:interface': $i18n.t('System'),
		'admin:authentication': $i18n.t('System'),
		'admin:users': $i18n.t('System'),
		'admin:groups': $i18n.t('System'),
		'admin:teams': $i18n.t('System'),
		'admin:analytics': $i18n.t('System'),
		'admin:cluster': $i18n.t('System'),
		'admin:db': $i18n.t('System'),
		'admin:connections': $i18n.t('AI'),
		'admin:models': $i18n.t('AI'),
		'admin:subagents': $i18n.t('AI'),
		'admin:web': $i18n.t('Capabilities'),
		'admin:documents': $i18n.t('Capabilities'),
		'admin:images': $i18n.t('Capabilities'),
		'admin:audio': $i18n.t('Capabilities'),
		'admin:integrations': $i18n.t('Capabilities'),
		'admin:functions': $i18n.t('Capabilities'),
		'admin:code-execution': $i18n.t('Capabilities'),
		'admin:pipelines': $i18n.t('Capabilities')
	};
	// Reactive so headings re-render on language change: the template calls it untracked.
	$: settingGroupTitle = (tabId: string) =>
		(isAdminTab(tabId) ? adminSettingGroups[tabId] : personalSettingGroups[tabId]) ??
		$i18n.t('General');
	const shouldShowSettingGroup = (tabIds: string[], index: number) =>
		index === 0 || settingGroupTitle(tabIds[index]) !== settingGroupTitle(tabIds[index - 1]);
	// Code Execution and Pipelines are kept for existing setups, so they sit behind a closed
	// "Legacy" row at the end of Tools. It opens on click, when one of them gets selected, or
	// while searching.
	const legacyAdminTabs = ['admin:code-execution', 'admin:pipelines'];
	let showLegacyTabs = false;
	// Open once when a legacy tab becomes selected, but leave it collapsible afterwards.
	$: if (legacyAdminTabs.includes(selectedTab)) showLegacyTabs = true;
	$: legacyTabsOpen = showLegacyTabs || search.trim() !== '';
	$: adminTabGroups = filteredAdminSettings.reduce(
		(groups: { legacy: boolean; tabIds: string[] }[], tabId) => {
			const legacy = legacyAdminTabs.includes(tabId);
			const last = groups[groups.length - 1];
			if (
				last &&
				last.legacy === legacy &&
				settingGroupTitle(last.tabIds[0]) === settingGroupTitle(tabId)
			) {
				last.tabIds.push(tabId);
			} else {
				groups.push({ legacy, tabIds: [tabId] });
			}
			return groups;
		},
		[]
	);
	const settingGroupHeadingClass = (first: boolean) =>
		`hidden md:block shrink-0 text-[0.6875rem] text-base-500 dark:text-base-400 px-2 ${
			first ? 'mt-0.5' : 'mt-2'
		} mb-0.5`;

	let allSettings: SettingsTab[];
	$: allSettings = [
		{
			id: 'general',
			titleKey: 'settings.personal.general.title',
			title: $i18n.t('settings.personal.general.title'),
			searchKeys: [
				'settings.personal.general.themeColors.background',
				'settings.personal.general.themeColors.text',
				...($i18n.dir($i18n.language) === 'rtl'
					? ['Layout direction', 'Right to left', 'Left to right']
					: [])
			],
			searchPrefixes: [
				'settings.personal.general.sections.themeAndLanguage.',
				'settings.personal.general.theme',
				'settings.personal.general.language.',
				// $i18n.t('settings.personal.interface.title')
				'settings.personal.interface.'
			]
		},
		{
			id: 'shortcuts',
			titleKey: 'settings.personal.shortcuts.title',
			title: $i18n.t('settings.personal.shortcuts.title'),
			searchPrefixes: ['settings.personal.shortcuts.']
		},
		{
			id: 'audio',
			titleKey: 'settings.personal.audio.title',
			title: $i18n.t('settings.personal.audio.title'),
			searchPrefixes: ['settings.personal.audio.']
		},
		{
			id: 'account',
			titleKey: 'settings.personal.account.title',
			title: $i18n.t('settings.personal.account.title'),
			searchKeys: ['Advanced', 'User Variables'],
			searchPrefixes: [
				'settings.personal.account.',
				'settings.personal.general.sections.systemPrompt.',
				'settings.personal.general.sections.advancedParameters.',
				'settings.personal.general.modelParameters.',
				'settings.personal.general.parameters.'
			]
		},
		{
			id: 'personalization',
			titleKey: 'settings.personal.personalization.title',
			title: $i18n.t('settings.personal.personalization.title'),
			searchPrefixes: ['settings.personal.personalization.']
		},
		{
			id: 'notifications',
			titleKey: 'settings.personal.notifications.title',
			title: $i18n.t('settings.personal.notifications.title'),
			searchKeys: canUseNotificationTargets({ user: $user, config: $config })
				? ['Webhook', 'Target ID for notify']
				: [],
			searchPrefixes: ['settings.personal.notifications.']
		},
		{
			id: 'archived_chats',
			titleKey: 'settings.personal.archivedChats.title',
			title: $i18n.t('settings.personal.archivedChats.title'),
			searchPrefixes: ['settings.personal.archivedChats.']
		},
		{
			id: 'data_controls',
			titleKey: 'settings.personal.dataControls.title',
			title: $i18n.t('settings.personal.dataControls.title'),
			searchPrefixes: ['settings.personal.dataControls.']
		},
		{
			id: 'usage',
			titleKey: 'settings.personal.usage.title',
			title: $i18n.t('settings.personal.usage.title'),
			searchKeys: [
				'Lifetime tokens',
				'Peak tokens',
				'Longest active chat',
				'Current streak',
				'Longest streak',
				'Token activity',
				'Average tokens per chat',
				'Average messages per active day',
				'User messages',
				'Assistant messages',
				'Total chats'
			],
			searchPrefixes: ['settings.personal.usage.']
		},
		{
			id: 'about',
			titleKey: 'settings.personal.about.title',
			title: $i18n.t('settings.personal.about.title'),
			searchPrefixes: ['settings.personal.about.']
		}
	];
	let adminSettings: SettingsTab[];
	$: adminSettings = [
		{
			id: 'admin:general',
			titleKey: 'settings.admin.general.title',
			title: $i18n.t('settings.admin.general.title'),
			searchKeys: ['Add webhook', 'Send events for'],
			searchPrefixes: [
				'settings.admin.general.version.',
				'settings.admin.general.checkForUpdates.',
				'settings.admin.general.seeWhatSNew.',
				'settings.admin.general.help.',
				'settings.admin.general.license.',
				'settings.admin.general.webuiUrl.',
				'settings.admin.general.events.'
			]
		},
		{
			id: 'admin:authentication',
			titleKey: 'settings.admin.authentication.title',
			title: $i18n.t('settings.admin.authentication.title'),
			searchKeys: [
				'Multi-factor authentication',
				'MFA',
				'Require an authenticator for all users',
				'Allow OAuth sign-in without an authenticator',
				'Allow trusted-header sign-in without an authenticator'
			],
			searchPrefixes: ['settings.admin.authentication.']
		},
		{
			id: 'admin:users',
			titleKey: 'Users',
			title: $i18n.t('Users'),
			searchPrefixes: []
		},
		{
			id: 'admin:groups',
			titleKey: 'Groups',
			title: $i18n.t('Groups'),
			searchPrefixes: []
		},
		{
			id: 'admin:teams',
			titleKey: 'Teams',
			title: $i18n.t('Teams'),
			searchPrefixes: ['settings.team.']
		},
		{
			id: 'admin:features',
			titleKey: 'settings.admin.features.title',
			title: $i18n.t('settings.admin.features.title'),
			searchKeys: ['Chats', 'Notifications', 'Skills'],
			searchPrefixes: [
				'settings.admin.general.sections.features.',
				'settings.admin.general.communitySharing.',
				'settings.admin.general.messageRating.',
				'settings.admin.general.folders.',
				'settings.admin.general.folderMaxFileCount.',
				'settings.admin.general.memories.',
				'settings.admin.general.memorySystemContext.',
				'settings.admin.general.memoryUserCharLimit.',
				'settings.admin.general.memoryContextCharLimit.',
				'settings.admin.general.memoryBackgroundReview.',
				'settings.admin.general.memoryReviewInterval.',
				'settings.admin.general.skillLazyLoading.',
				'settings.admin.general.skillContentMaxChars.',
				'settings.admin.general.skillPreviewMaxChars.',
				'settings.admin.general.viewChatMaxChars.',
				'settings.admin.general.toolOutputMaxChars.',
				'settings.admin.general.toolSandbox',
				'settings.admin.general.notes.',
				'settings.admin.general.comments.',
				'settings.admin.general.notifications.',
				'settings.admin.general.channels.',
				'settings.admin.general.encryptedChannels.',
				'settings.admin.general.modelResponseMode.',
				'settings.admin.general.teams.',
				'settings.admin.general.tasks.',
				'settings.admin.general.canvas.',
				'settings.admin.general.artifacts.',
				'settings.admin.general.apps.',
				'settings.admin.general.tether.',
				'settings.admin.general.calendar',
				'settings.admin.general.automations.',
				'settings.admin.general.automationWebhooks.',
				'settings.admin.general.automationCodeTimeout.',
				'settings.admin.general.userWebhooks.',
				'settings.admin.general.userStatus.',
				'settings.admin.general.responseWatermark.',
				// $i18n.t('settings.admin.interface.sections.chat.title')
				'settings.admin.interface.sections.chat.',
				'settings.admin.interface.contextCompaction',
				'settings.admin.interface.tokenThreshold.',
				'settings.admin.interface.tokenCap.',
				'settings.admin.interface.retainedMessages.',
				'settings.admin.interface.sections.tools.',
				'settings.admin.interface.toolCallLabels.',
				'settings.admin.interface.toolPermissions',
				'settings.admin.interface.toolSearch',
				'settings.admin.interface.programmaticToolCalling',
				'settings.admin.interface.availableVariables.',
				'settings.admin.interface.visualizationPrompt.'
			]
		},
		{
			id: 'admin:system-model',
			titleKey: 'settings.admin.systemModel.title',
			title: $i18n.t('settings.admin.systemModel.title'),
			searchKeys: ['Chats', 'Search', 'Input', 'Prompts'],
			searchPrefixes: [
				// $i18n.t('settings.admin.interface.sections.generation.title')
				'settings.admin.interface.sections.generation.',
				'settings.admin.interface.systemModel',
				'settings.admin.interface.localSystemModel.',
				'settings.admin.interface.externalSystemModel.',
				'settings.admin.interface.titleGeneration',
				'settings.admin.interface.followUpGeneration',
				'settings.admin.interface.tagsGeneration',
				'settings.admin.interface.autocompleteGeneration',
				'settings.admin.interface.retrievalQueryGeneration.',
				'settings.admin.interface.webSearchQueryGeneration.',
				'settings.admin.interface.queryGenerationModel.',
				'settings.admin.interface.queryGenerationPrompt.',
				'settings.admin.interface.imagePromptGenerationPrompt.',
				'settings.admin.interface.toolsFunctionCallingPrompt.',
				'settings.admin.interface.voiceModePrompt.',
				'settings.admin.interface.promptTemplate.',
				'settings.admin.interface.availableVariables.',
				'settings.personal.general.parameters.'
			]
		},
		{
			id: 'admin:interface',
			titleKey: 'settings.admin.interface.title',
			title: $i18n.t('settings.admin.interface.title'),
			searchKeys: ['Default Interface Settings', 'Visibility', ...Object.values(CONTROL_LABELS)],
			searchPrefixes: [
				'settings.admin.general.sections.ui.',
				'settings.admin.general.translations.',
				'settings.admin.general.banners.',
				'settings.admin.general.addBanner.',
				'settings.admin.interface.visibility',
				'settings.personal.interface.'
			]
		},
		{
			id: 'admin:analytics',
			titleKey: 'settings.admin.analytics.title',
			title: $i18n.t('settings.admin.analytics.title'),
			searchPrefixes: ['settings.admin.analytics.']
		},
		{
			id: 'admin:cluster',
			titleKey: 'settings.admin.cluster.title',
			title: $i18n.t('settings.admin.cluster.title'),
			searchKeys: ['Force Sync All', 'Replication', 'Cluster Revision', 'Redis Pub/Sub active'],
			searchPrefixes: ['settings.admin.cluster.']
		},
		{
			id: 'admin:db',
			titleKey: 'settings.admin.db.title',
			title: $i18n.t('settings.admin.db.title'),
			searchPrefixes: ['settings.admin.db.']
		},
		{
			id: 'admin:connections',
			titleKey: 'settings.admin.connections.title',
			title: $i18n.t('settings.admin.connections.title'),
			searchKeys: $config?.features?.enable_runtimes ? ['Runtimes'] : [],
			searchPrefixes: [
				'settings.admin.connections.openaiApi.',
				'settings.admin.connections.ollamaApi.',
				'settings.admin.connections.searchProviders.',
				// $i18n.t('settings.admin.connections.manageOpenaiApiConnections.label')
				// $i18n.t('settings.admin.connections.manageOllamaApiConnections.label')
				'settings.admin.connections.manage',
				'settings.admin.connections.addConnection.'
			]
		},
		{
			id: 'admin:models',
			titleKey: 'settings.admin.models.title',
			title: $i18n.t('settings.admin.models.title'),
			searchKeys: ['Model controls', 'Manage Ollama', 'Create a model', 'Patterns', 'Conditions'],
			searchPrefixes: [
				'settings.admin.models.',
				'settings.admin.connections.cacheBaseModelList.',
				'settings.admin.connections.refreshModels.',
				'settings.personal.general.parameters.'
			]
		},
		{
			id: 'admin:subagents',
			titleKey: 'settings.admin.subagents.title',
			title: $i18n.t('settings.admin.subagents.title'),
			searchPrefixes: ['settings.admin.subagents.']
		},
		{
			id: 'admin:integrations',
			titleKey: 'settings.admin.integrations.title',
			title: $i18n.t('settings.admin.integrations.title'),
			searchKeys: [
				'Add Knowledge Connection',
				'Endpoint',
				'Timeout',
				'API Key / Token',
				'List stores as knowledge bases',
				'Store IDs',
				'Vector Stores',
				'Collection Field',
				'Content Field',
				'Vector Field',
				'Metadata Field',
				'Document ID Field',
				'Test Query',
				'Rerank results',
				...($config?.features?.enable_apps ? ['App URL', 'App handle', 'Public key', 'Scopes'] : [])
			],
			searchPrefixes: ['settings.admin.integrations.', 'settings.admin.general.apps.']
		},
		{
			id: 'admin:documents',
			titleKey: 'settings.admin.documents.title',
			title: $i18n.t('settings.admin.documents.title'),
			searchKeys: ['Docling Parameters', 'Mistral OCR Parameters'],
			searchPrefixes: ['settings.admin.documents.']
		},
		{
			id: 'admin:web',
			titleKey: 'settings.admin.web.title',
			title: $i18n.t('settings.admin.web.title'),
			searchKeys: ['Staan API Key', 'Market', 'Max Snippets'],
			searchPrefixes: ['settings.admin.web.']
		},
		{
			id: 'admin:images',
			titleKey: 'Images & Videos',
			title: $i18n.t('Images & Videos'),
			searchKeys: [
				'Connection Type',
				'Image Size',
				'Edit Image Size',
				'Steps',
				'Endpoint Method',
				'Generation Workflow',
				'Edit Workflow',
				'Video Size',
				'Video Length',
				'Frame Rate',
				'Video Workflow',
				'API Version',
				'Headers',
				'Additional Parameters'
			],
			searchPrefixes: ['settings.admin.images.', 'settings.admin.videos.']
		},
		{
			id: 'admin:audio',
			titleKey: 'settings.admin.audio.title',
			title: $i18n.t('settings.admin.audio.title'),
			searchKeys: [
				'Voice calls',
				'Call mode',
				'Provider',
				'Authentication',
				'OpenAI Realtime',
				'Voice Model',
				'Input Transcription Model',
				'Prompt Template',
				'settings.audio.realtime.azureUrl',
				'settings.audio.realtime.deployment',
				'settings.audio.realtime.entra',
				'settings.audio.realtime.inputParams'
			],
			searchPrefixes: ['settings.admin.audio.']
		},
		{
			id: 'admin:functions',
			titleKey: 'Functions',
			title: $i18n.t('Functions'),
			searchPrefixes: []
		},
		{
			id: 'admin:code-execution',
			titleKey: 'settings.admin.codeExecution.title',
			title: $i18n.t('settings.admin.codeExecution.title'),
			searchPrefixes: ['settings.admin.codeExecution.']
		},
		{
			id: 'admin:pipelines',
			titleKey: 'settings.admin.pipelines.title',
			title: $i18n.t('settings.admin.pipelines.title'),
			searchPrefixes: ['settings.admin.pipelines.']
		}
	];
	let availableSettings: SettingsTab[] = [];
	let filteredSettings: string[] = [];
	let filteredPersonalSettings: string[] = [];
	let listedPersonalSettings: string[] = [];
	let filteredAdminSettings: string[] = [];

	let search = '';
	let showSearch = false;
	let searchInput: HTMLInputElement;
	let searchButton: HTMLButtonElement;
	let englishRequested = false;
	$: if (modalShow && !englishRequested) {
		englishRequested = true;
		$i18n.loadLanguages('en-US').catch((error: unknown) => {
			console.error(error);
		});
	}

	const getAvailableSettings = (personalTabs: SettingsTab[], administratorTabs: SettingsTab[]) => {
		const personalSettings = personalTabs.filter((tab) => {
			if (tab.id === 'audio') {
				return (
					$user?.role === 'admin' ||
					($user?.permissions?.chat?.stt ?? true) ||
					($user?.permissions?.chat?.tts ?? true) ||
					($user?.permissions?.chat?.call ?? true)
				);
			}

			if (tab.id === 'usage') {
				return $visibleControls['settings.usage'];
			}

			if (tab.id === 'personalization') {
				return (
					$config?.features?.enable_memories &&
					($user?.role === 'admin' || ($user?.permissions?.features?.memories ?? true))
				);
			}

			return true;
		});

		return (
			$user?.role === 'admin' ? [...personalSettings, ...administratorTabs] : personalSettings
		).filter(
			(tab) =>
				(tab.id !== 'admin:functions' || !!$config?.features?.enable_functions) &&
				(tab.id !== 'admin:teams' || !!$config?.features?.enable_teams)
		);
	};

	$: searchIndex = buildSettingsSearchIndex(availableSettings, english, $i18n, {
		user: $user,
		config: $config
	});
	$: filteredSettings = searchSettingsTabs(searchIndex, search);
	$: filteredPersonalSettings = filteredSettings.filter((id) => !isAdminTab(id));
	// On desktop About is pinned under the tab list, like the user menu under the main sidebar.
	$: listedPersonalSettings = $mobile
		? filteredPersonalSettings
		: filteredPersonalSettings.filter((id) => id !== 'about');
	$: pinnedAbout = !$mobile && filteredPersonalSettings.includes('about');
	$: filteredAdminSettings = filteredSettings.filter(isAdminTab);

	// bound to the open admin page; true while it has unsaved changes
	let dirty = false;
	$: if (!modalShow) dirty = false;
	const canLeave = () => !dirty || window.confirm($i18n.t('Discard unsaved changes?'));
	const close = () => {
		if (canLeave()) modalShow = false;
	};
	beforeNavigate(({ cancel, willUnload }) => {
		if (willUnload && dirty) cancel();
	});

	const selectTab = (id: string) => {
		if (!availableSettings.some((tab) => tab.id === id) || id === selectedTab) return;
		if (!canLeave()) return;
		dirty = false;
		selectedTab = id;
	};

	const toggleSearch = async () => {
		showSearch = !(showSearch || search);
		if (!showSearch) search = '';
		await tick();
		(showSearch ? searchInput : searchButton)?.focus();
	};

	const searchKeydown = (event: KeyboardEvent) => {
		if (event.isComposing || event.keyCode === 229) return;
		if (event.key === 'Escape' && (search || $mobile)) {
			event.preventDefault();
			event.stopPropagation();
			if (search) search = '';
			else toggleSearch();
		} else if (event.key === 'Enter') {
			event.preventDefault();
			if (filteredSettings.length) selectTab(filteredSettings[0]);
		}
	};

	const saveSettings = async (updated: Record<string, any>) => {
		const saved = await updateUserSettings(getAccessToken(), {
			ui: updated
		}).catch((error) => {
			toast.error(`${error}`);
			throw error;
		});
		personalUiSettings =
			saved?.ui && typeof saved.ui === 'object' && !Array.isArray(saved.ui) ? saved.ui : {};
		await settings.set(
			mergeUiSettings($config?.ui?.default_interface_settings ?? {}, personalUiSettings)
		);
	};

	const adminConfigSaveHandler = async () => {
		toast.success($i18n.t('Settings saved successfully!'));
		await tick();
		await config.set(await getBackendConfig());
	};

	// Shares its width with the main sidebar, so it uses the main sidebar's bounds and storage.
	const MIN_SIDEBAR_WIDTH = 220;
	const MAX_SIDEBAR_WIDTH = 480;
	let resizeStart: { x: number; width: number } | null = null;

	const setSidebarWidth = (width: number) =>
		sidebarWidth.set(Math.min(MAX_SIDEBAR_WIDTH, Math.max(MIN_SIDEBAR_WIDTH, width)));

	const resizeStartHandler = (e: PointerEvent) => {
		e.preventDefault();
		(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
		resizeStart = { x: e.clientX, width: $sidebarWidth };
		document.body.style.userSelect = 'none';
	};

	const resizeEndHandler = () => {
		if (!resizeStart) return;
		resizeStart = null;
		document.body.style.userSelect = '';
		localStorage.setItem('sidebarWidth', String($sidebarWidth));
	};

	const resizeKeyHandler = (e: KeyboardEvent) => {
		if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
		e.preventDefault();
		setSidebarWidth(
			$sidebarWidth +
				(e.key === 'ArrowLeft' ? -10 : 10) * (document.documentElement.dir === 'rtl' ? -1 : 1)
		);
		localStorage.setItem('sidebarWidth', String($sidebarWidth));
	};

	// Side padding sits inside each part of a page, not around the panel, so scroll areas reach
	// the window edge and keep their scrollbar there. Rows such as Save keep 12px on the right.
	const pagePaddingClass = [
		'[&>*>.overflow-y-auto]:px-4 md:[&>*>.overflow-y-auto]:px-5',
		'[&>.overflow-y-auto]:px-4 md:[&>.overflow-y-auto]:px-5',
		'[&>*:not(.overflow-y-auto)>*:not(.overflow-y-auto)]:ps-4 [&>*:not(.overflow-y-auto)>*:not(.overflow-y-auto)]:pe-3 md:[&>*:not(.overflow-y-auto)>*:not(.overflow-y-auto)]:ps-5'
	].join(' ');
	// Caps a page's scrolling content at the chat's width (58rem), keeping at least the usual side
	// padding. The vertical padding also sits inside the scroll area, so it scrolls with the content,
	// and shrinks to nothing as the extra side room does, so a narrow page sits under the breadcrumb.
	// Data-heavy pages use the full width and sit right under the breadcrumb.
	const fullWidthTabs = [
		'archived_chats',
		'usage',
		'admin:analytics',
		'admin:models',
		'admin:users',
		'admin:groups',
		'admin:teams',
		'admin:functions'
	];
	const chatWidthClass = [
		'[&>*>.overflow-y-auto]:ps-[max(1rem,calc((100%_-_58rem)/2))]! [&>*>.overflow-y-auto]:pe-[max(1rem,calc((100%_-_58rem)/2))]!',
		'md:[&>*>.overflow-y-auto]:ps-[max(1.25rem,calc((100%_-_58rem)/2))]! md:[&>*>.overflow-y-auto]:pe-[max(1.25rem,calc((100%_-_58rem)/2))]!',
		'[&>.overflow-y-auto]:ps-[max(1rem,calc((100%_-_58rem)/2))]! [&>.overflow-y-auto]:pe-[max(1rem,calc((100%_-_58rem)/2))]!',
		'md:[&>.overflow-y-auto]:ps-[max(1.25rem,calc((100%_-_58rem)/2))]! md:[&>.overflow-y-auto]:pe-[max(1.25rem,calc((100%_-_58rem)/2))]!',
		'md:[&>*>.overflow-y-auto]:py-[clamp(0px,calc((100%_-_58rem)/2),1.5rem)] md:[&>.overflow-y-auto]:py-[clamp(0px,calc((100%_-_58rem)/2),1.5rem)]'
	].join(' ');

	const tabButtonClass = (active: boolean) =>
		`flex items-center gap-1.5 h-7 px-2 md:w-full shrink-0 rounded-lg text-xs text-start transition-colors duration-75 ${
			active
				? 'text-base-900 dark:text-base-0 bg-base-1000/[0.035] dark:bg-base-0/[0.045]'
				: 'text-base-700 hover:text-base-900 dark:text-base-300 dark:hover:text-base-100'
		}`;

	// The tab list fades at an edge while more tabs are scrolled past it, like the main sidebar.
	let tabsElement: HTMLElement;
	let tabsFadeTop = false;
	let tabsFadeBottom = false;
	const updateTabsFade = () => {
		if (!tabsElement) return;
		tabsFadeTop = tabsElement.scrollTop > 0;
		tabsFadeBottom =
			Math.ceil(tabsElement.scrollTop + tabsElement.clientHeight) < tabsElement.scrollHeight;
	};
	$: if (tabsElement && modalShow && filteredSettings && legacyTabsOpen !== undefined) {
		tick().then(updateTabsFade);
	}

	let selectedTab = 'general';
	const scrollToSelectedTab = async () => {
		if (!browser || !modalShow || !selectedTab) {
			return;
		}

		await tick();
		const tabElement = document.querySelector<HTMLElement>(
			'#settings-tabs-container [role="tab"][aria-selected="true"]'
		);
		tabElement?.scrollIntoView({ behavior: 'smooth', block: 'nearest', inline: 'start' });
	};

	$: if ($user?.role !== 'admin' && isAdminTab(selectedTab)) {
		selectedTab = 'general';
	}

	$: if (
		$config &&
		$user &&
		availableSettings.length &&
		!availableSettings.some((tab) => tab.id === selectedTab)
	) {
		selectedTab = 'general';
	}

	$: if (modalShow && selectedTab) {
		scrollToSelectedTab();
		onTabChange(selectedTab);
	}

	$: if ($config && $user) {
		availableSettings = getAvailableSettings(allSettings, adminSettings);
	}
</script>

<svelte:window on:resize={updateTabsFade} />

<svelte:head>
	<!-- LICENSE covers this Open WebUI browser-title identifier.
	Do not alter, remove, obscure, or replace it except as LICENSE permits:
	https://docs.openwebui.com/license. -->
	{#if modalShow}
		<title
			>{availableSettings.find((tab) => tab.id === selectedTab)?.title ?? $i18n.t('Settings')} / {$WEBUI_NAME}</title
		>
	{/if}
</svelte:head>

<Modal
	size="full"
	containerClassName="p-0 [scrollbar-gutter:auto]!"
	className="h-[100dvh] flex flex-col md:flex-row bg-base-0 dark:bg-base-900 border-0! overflow-hidden"
	ariaLabel={$i18n.t('Settings')}
	show={modalShow && mounted}
	onRequestClose={close}
>
	<nav
		id="settings-tabs-container"
		class="relative shrink-0 min-w-0 md:min-h-0 flex flex-col border-b md:border-b-0 md:border-e border-base-50 dark:border-base-850/30 md:bg-base-50 md:dark:bg-base-950 md:w-[var(--sidebar-width)]"
		style="--sidebar-width: {$sidebarWidth}px"
	>
		<div class="flex items-center gap-1 m-1 md:mt-2 md:mb-1 shrink-0">
			<button
				class="flex flex-1 items-center gap-1.5 h-7 px-2 rounded-lg text-xs text-base-600 dark:text-base-400 hover:text-base-900 dark:hover:text-base-100 transition-colors duration-75"
				type="button"
				on:click={close}
			>
				<span class="flex size-3.5 shrink-0 items-center justify-center">
					<ChevronLeft className="size-3" strokeWidth="2" />
				</span>
				<span>{$i18n.t('Back')}</span>
			</button>
			<button
				bind:this={searchButton}
				type="button"
				class="flex md:hidden size-7 shrink-0 items-center justify-center rounded-lg text-base-600 hover:bg-base-1000/[0.035] hover:text-base-700 dark:text-base-500 dark:hover:bg-base-0/[0.045] dark:hover:text-base-300"
				aria-label={$i18n.t('Search')}
				aria-expanded={showSearch || !!search}
				aria-controls="search-input-settings-modal"
				on:click={toggleSearch}
			>
				<Search className="size-3.5" strokeWidth="1.5" />
			</button>
		</div>

		{#if !$mobile || showSearch || search}
			<div
				class="flex items-center gap-1.5 h-7 px-2 mx-1 md:mx-2 mb-0.5 shrink-0 rounded-lg border border-base-100/50 bg-base-0 text-xs text-base-400 transition-colors focus-within:border-blue-400 dark:border-base-0/[0.04] dark:bg-base-900 dark:text-base-600 dark:focus-within:border-blue-500"
			>
				<div class="flex shrink-0">
					<Search className="size-3.5" strokeWidth="2" />
				</div>
				<label class="sr-only" for="search-input-settings-modal">{$i18n.t('Search')}</label>
				<input
					bind:this={searchInput}
					data-settings-search
					class="w-full text-xs bg-transparent outline-hidden text-base-700 placeholder:text-base-300 dark:text-base-300 dark:placeholder:text-base-700"
					bind:value={search}
					id="search-input-settings-modal"
					on:keydown={searchKeydown}
					placeholder={$i18n.t('Search')}
				/>
			</div>
		{/if}

		<div class="sr-only" role="status" aria-live="polite">
			{search
				? filteredSettings.length
					? $i18n.t('Matching tabs: {{count}}', { count: filteredSettings.length })
					: $i18n.t('No matches')
				: ''}
		</div>

		<div class="relative flex min-w-0 flex-1 min-h-0 flex-col">
			<div
				bind:this={tabsElement}
				on:scroll={updateTabsFade}
				on:wheel={(e) => {
					if ($mobile && e.deltaY !== 0 && !e.ctrlKey) {
						e.preventDefault();
						e.currentTarget.scrollLeft += e.deltaY;
					}
				}}
				class="tabs scrollbar-none max-h-32 md:max-h-none flex min-w-0 flex-1 min-h-0 overflow-x-auto md:overflow-x-hidden md:overflow-y-auto md:flex-col p-1 ps-0 md:px-2 gap-px"
			>
				{#if listedPersonalSettings.length > 0}
					<div role="tablist" aria-label={$i18n.t('Personal')} class="contents">
						{#each listedPersonalSettings as tabId, index (tabId)}
							{#if shouldShowSettingGroup(listedPersonalSettings, index)}
								<span class={settingGroupHeadingClass(index === 0)}>
									{settingGroupTitle(tabId)}
								</span>
							{/if}

							{#if tabId === 'general'}
								<button
									role="tab"
									aria-controls="tab-general"
									aria-selected={selectedTab === 'general'}
									class={tabButtonClass(selectedTab === 'general')}
									on:click={() => {
										selectTab('general');
									}}
								>
									<AdjustmentsHorizontalOutline className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.general.title')}</span>
								</button>
							{:else if tabId === 'notifications'}
								<button
									role="tab"
									aria-controls="tab-notifications"
									aria-selected={selectedTab === 'notifications'}
									class={tabButtonClass(selectedTab === 'notifications')}
									on:click={() => {
										selectTab('notifications');
									}}
								>
									<AppNotification className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.notifications.title')}</span>
								</button>
							{:else if tabId === 'shortcuts'}
								<button
									role="tab"
									aria-controls="tab-shortcuts"
									aria-selected={selectedTab === 'shortcuts'}
									class={tabButtonClass(selectedTab === 'shortcuts')}
									on:click={() => {
										selectTab('shortcuts');
									}}
								>
									<KeyCommand className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.shortcuts.title')}</span>
								</button>
							{:else if tabId === 'personalization'}
								<button
									role="tab"
									aria-controls="tab-personalization"
									aria-selected={selectedTab === 'personalization'}
									class={tabButtonClass(selectedTab === 'personalization')}
									on:click={() => {
										selectTab('personalization');
									}}
								>
									<Face className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.personalization.title')}</span>
								</button>
							{:else if tabId === 'audio'}
								<button
									role="tab"
									aria-controls="tab-audio"
									aria-selected={selectedTab === 'audio'}
									class={tabButtonClass(selectedTab === 'audio')}
									on:click={() => {
										selectTab('audio');
									}}
								>
									<SoundHigh className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.audio.title')}</span>
								</button>
							{:else if tabId === 'data_controls'}
								<button
									role="tab"
									aria-controls="tab-data-controls"
									aria-selected={selectedTab === 'data_controls'}
									class={tabButtonClass(selectedTab === 'data_controls')}
									on:click={() => {
										selectTab('data_controls');
									}}
								>
									<ShieldCheck className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.dataControls.title')}</span>
								</button>
							{:else if tabId === 'usage'}
								<button
									role="tab"
									aria-controls="tab-usage"
									aria-selected={selectedTab === 'usage'}
									class={tabButtonClass(selectedTab === 'usage')}
									on:click={() => {
										selectTab('usage');
									}}
								>
									<StatUp className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.usage.title')}</span>
								</button>
							{:else if tabId === 'archived_chats'}
								<button
									role="tab"
									aria-controls="tab-archived-chats"
									aria-selected={selectedTab === 'archived_chats'}
									class={tabButtonClass(selectedTab === 'archived_chats')}
									on:click={() => {
										selectTab('archived_chats');
									}}
								>
									<Archive className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.archivedChats.title')}</span>
								</button>
							{:else if tabId === 'account'}
								<button
									role="tab"
									aria-controls="tab-account"
									aria-selected={selectedTab === 'account'}
									class={tabButtonClass(selectedTab === 'account')}
									on:click={() => {
										selectTab('account');
									}}
								>
									<UserCircleAlt className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.account.title')}</span>
								</button>
							{:else if tabId === 'about'}
								<button
									role="tab"
									aria-controls="tab-about"
									aria-selected={selectedTab === 'about'}
									class={tabButtonClass(selectedTab === 'about')}
									on:click={() => {
										selectTab('about');
									}}
								>
									<InfoCircle className="size-3.5" strokeWidth="2" />
									<span>{$i18n.t('settings.personal.about.title')}</span>
								</button>
							{/if}
						{/each}
					</div>
				{/if}

				{#if $user?.role === 'admin' && filteredAdminSettings.length > 0}
					<div
						class="hidden md:block shrink-0 self-stretch h-px mx-2 my-2 bg-base-100/40 dark:bg-base-0/[0.025]"
					></div>

					<div role="group" aria-label={$i18n.t('Admin')} class="contents">
						{#each adminTabGroups as group, groupIndex (group.tabIds[0])}
							{#if !group.legacy || groupIndex === 0 || settingGroupTitle(group.tabIds[0]) !== settingGroupTitle(adminTabGroups[groupIndex - 1].tabIds[0])}
								<span
									id="settings-admin-group-{groupIndex}"
									class={settingGroupHeadingClass(groupIndex === 0)}
								>
									{settingGroupTitle(group.tabIds[0])}
								</span>
							{/if}

							{#if group.legacy}
								<button
									id="settings-admin-legacy"
									type="button"
									aria-expanded={legacyTabsOpen}
									class="flex items-center gap-1.5 h-7 px-2 md:w-full shrink-0 rounded-lg text-xs text-start text-base-500 hover:text-base-700 dark:text-base-500 dark:hover:text-base-300 transition-colors duration-75"
									on:click={() => {
										showLegacyTabs = !showLegacyTabs;
									}}
								>
									<!-- Small chevron in an icon-sized slot, so the label lines up with the tabs. -->
									<span class="flex size-3.5 shrink-0 items-center justify-center">
										<ChevronRight
											className="size-2.5 transition-transform duration-75 {legacyTabsOpen
												? 'rotate-90'
												: ''}"
											strokeWidth="2.5"
										/>
									</span>
									<span>{$i18n.t('Legacy')}</span>
								</button>
							{/if}
							{#if !group.legacy || legacyTabsOpen}
								<div
									role="tablist"
									aria-labelledby={group.legacy
										? 'settings-admin-legacy'
										: `settings-admin-group-${groupIndex}`}
									class="contents"
								>
									{#each group.tabIds as tabId (tabId)}
										{@const tab = adminSettings.find((setting) => setting.id === tabId)}
										{#if tab}
											<button
												role="tab"
												aria-controls={adminTabPanelId(tab.id)}
												aria-selected={selectedTab === tab.id}
												class="{tabButtonClass(selectedTab === tab.id)} {group.legacy
													? 'md:ps-4'
													: ''}"
												on:click={() => {
													selectTab(tab.id);
												}}
											>
												<AdminTabIcon
													id={adminTabSegment(tab.id)}
													className="size-3.5"
													strokeWidth="2"
												/>
												<span>{tab.title}</span>
											</button>
										{/if}
									{/each}
								</div>
							{/if}
						{/each}
					</div>
				{/if}

				{#if filteredSettings.length === 0}
					<div class="px-2 py-1 text-xs text-base-600 dark:text-base-500">
						{$i18n.t('No matches')}
					</div>
				{/if}
			</div>

			<div
				class="{tabsFadeTop
					? 'md:block'
					: ''} hidden sidebar-bg-gradient-to-b bg-linear-to-b from-base-50 dark:from-base-950 to-transparent pointer-events-none absolute inset-x-0 top-0 h-6"
			></div>
			<div
				class="{tabsFadeBottom
					? 'md:block'
					: ''} hidden sidebar-bg-gradient-to-t bg-linear-to-t from-base-50 dark:from-base-950 to-transparent pointer-events-none absolute inset-x-0 bottom-0 h-6"
			></div>
		</div>

		{#if pinnedAbout}
			<div role="tablist" aria-label={$i18n.t('Data')} class="shrink-0 mx-2 mb-2">
				<button
					role="tab"
					aria-controls="tab-about"
					aria-selected={selectedTab === 'about'}
					class={tabButtonClass(selectedTab === 'about')}
					on:click={() => {
						selectTab('about');
					}}
				>
					<InfoCircle className="size-3.5" strokeWidth="2" />
					<span>{$i18n.t('settings.personal.about.title')}</span>
				</button>
			</div>
		{/if}

		{#if !$mobile}
			<!-- svelte-ignore a11y_no_noninteractive_tabindex a11y_no_noninteractive_element_interactions -->
			<div
				class="group absolute inset-y-0 -end-1.5 z-10 hidden md:flex w-3 justify-center cursor-col-resize"
				style="touch-action: none;"
				role="separator"
				tabindex="0"
				aria-label={$i18n.t('Resize panel')}
				aria-orientation="vertical"
				aria-valuenow={$sidebarWidth}
				aria-valuemin={MIN_SIDEBAR_WIDTH}
				aria-valuemax={MAX_SIDEBAR_WIDTH}
				on:pointerdown={resizeStartHandler}
				on:pointermove={(e) => {
					if (resizeStart)
						setSidebarWidth(
							resizeStart.width +
								(e.clientX - resizeStart.x) * (document.documentElement.dir === 'rtl' ? -1 : 1)
						);
				}}
				on:pointerup={resizeEndHandler}
				on:pointercancel={resizeEndHandler}
				on:keydown={resizeKeyHandler}
			>
				<div
					class="w-px h-full transition group-hover:bg-base-200 dark:group-hover:bg-base-800"
				></div>
			</div>
		{/if}
	</nav>

	<div class="flex-1 min-w-0 min-h-0 flex flex-col">
		<nav
			aria-label={$i18n.t('Breadcrumb')}
			class="shrink-0 flex items-center h-7 mt-2 px-4 md:px-5"
		>
			<ol class="flex items-center gap-1.5 min-w-0 text-[0.8125rem]">
				<li class="shrink-0 text-base-600 dark:text-base-400">{$i18n.t('Settings')}</li>
				<li class="flex shrink-0 text-base-400 dark:text-base-600" aria-hidden="true">
					<ChevronRight className="size-3" strokeWidth="2" />
				</li>
				<li class="truncate text-base-900 dark:text-base-0" aria-current="page">
					{availableSettings.find((tab) => tab.id === selectedTab)?.title ?? ''}
				</li>
			</ol>
		</nav>
		<div
			class="flex-1 min-h-0 overflow-hidden {fullWidthTabs.includes(selectedTab)
				? 'mt-1'
				: 'mt-3'} pb-3 {pagePaddingClass} {($settings?.widescreenMode ?? null) ||
			fullWidthTabs.includes(selectedTab)
				? ''
				: chatWidthClass}"
			id={isAdminTab(selectedTab) ? adminTabPanelId(selectedTab) : undefined}
		>
			{#if selectedTab === 'general'}
				{#await import('./Settings/General.svelte') then { default: General }}
					<General
						{saveSettings}
						personalSettingsValue={personalUiSettings}
						on:save={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'notifications'}
				{#await import('./Settings/Notifications.svelte') then { default: Notifications }}
					<Notifications {saveSettings} />
				{/await}
			{:else if selectedTab === 'shortcuts'}
				{#await import('./Settings/Shortcuts.svelte') then { default: Shortcuts }}
					<Shortcuts {saveSettings} />
				{/await}
			{:else if selectedTab === 'personalization'}
				{#await import('./Settings/Personalization.svelte') then { default: Personalization }}
					<Personalization
						{saveSettings}
						on:save={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'audio'}
				{#await import('./Settings/Audio.svelte') then { default: Audio }}
					<Audio
						{saveSettings}
						on:save={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'data_controls'}
				{#await import('./Settings/DataControls.svelte') then { default: DataControls }}
					<DataControls {saveSettings} />
				{/await}
			{:else if selectedTab === 'usage'}
				{#await import('./Settings/Usage.svelte') then { default: Usage }}
					<Usage />
				{/await}
			{:else if selectedTab === 'archived_chats'}
				{#await import('./Settings/ArchivedChats.svelte') then { default: ArchivedChats }}
					<ArchivedChats />
				{/await}
			{:else if selectedTab === 'account'}
				{#await import('./Settings/Account.svelte') then { default: Account }}
					<Account
						{saveSettings}
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'about'}
				{#await import('./Settings/About.svelte') then { default: About }}
					<About />
				{/await}
			{:else if selectedTab === 'admin:general'}
				{#await import('$lib/components/admin/Settings/General.svelte') then { default: AdminGeneral }}
					<AdminGeneral bind:dirty saveHandler={adminConfigSaveHandler} />
				{/await}
			{:else if selectedTab === 'admin:features'}
				{#await import('$lib/components/admin/Settings/Features.svelte') then { default: AdminFeatures }}
					<AdminFeatures bind:dirty saveHandler={adminConfigSaveHandler} />
				{/await}
			{:else if selectedTab === 'admin:system-model'}
				{#await import('$lib/components/admin/Settings/SystemModel.svelte') then { default: AdminSystemModel }}
					<AdminSystemModel
						bind:dirty
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:authentication'}
				{#await import('$lib/components/admin/Settings/Authentication.svelte') then { default: AdminAuthentication }}
					<AdminAuthentication bind:dirty />
				{/await}
			{:else if selectedTab === 'admin:connections'}
				{#await import('$lib/components/admin/Settings/Connections.svelte') then { default: AdminConnections }}
					<AdminConnections
						on:save={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:models'}
				{#await import('$lib/components/admin/Settings/Models.svelte') then { default: AdminModels }}
					<AdminModels bind:tabState />
				{/await}
			{:else if selectedTab === 'admin:subagents'}
				{#await import('$lib/components/admin/Settings/Subagents.svelte') then { default: AdminSubagents }}
					<AdminSubagents bind:dirty />
				{/await}
			{:else if selectedTab === 'admin:users'}
				{#await import('$lib/components/admin/Users/UserList.svelte') then { default: AdminUsers }}
					<div class="flex h-full flex-col">
						<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
							<AdminUsers />
						</div>
					</div>
				{/await}
			{:else if selectedTab === 'admin:groups'}
				{#await import('$lib/components/admin/Users/Groups.svelte') then { default: AdminGroups }}
					<div class="flex h-full flex-col">
						<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
							<AdminGroups openGroupId={typeof tabState?.id === 'string' ? tabState.id : ''} />
						</div>
					</div>
				{/await}
			{:else if selectedTab === 'admin:teams'}
				{#await import('$lib/components/admin/Users/Teams.svelte') then { default: AdminTeams }}
					<div class="flex h-full flex-col">
						<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
							<AdminTeams />
						</div>
					</div>
				{/await}
			{:else if selectedTab === 'admin:functions'}
				{#await import('$lib/components/admin/Functions.svelte') then { default: AdminFunctions }}
					<div class="flex h-full flex-col">
						<div class="flex-1 min-h-0 overflow-y-auto scrollbar-hover pe-1.5">
							<AdminFunctions
								openFunctionId={typeof tabState?.id === 'string' ? tabState.id : ''}
							/>
						</div>
					</div>
				{/await}
			{:else if selectedTab === 'admin:analytics'}
				{#await import('$lib/components/admin/Analytics.svelte') then { default: AdminAnalytics }}
					<AdminAnalytics openView={typeof tabState?.id === 'string' ? tabState.id : ''} />
				{/await}
			{:else if selectedTab === 'admin:cluster'}
				{#await import('$lib/components/admin/Settings/Cluster.svelte') then { default: AdminCluster }}
					<AdminCluster />
				{/await}
			{:else if selectedTab === 'admin:integrations'}
				{#await import('$lib/components/admin/Settings/Integrations.svelte') then { default: AdminIntegrations }}
					<AdminIntegrations
						{saveSettings}
						addMachine={typeof tabState?.addMachine === 'string' ? tabState.addMachine : ''}
					/>
				{/await}
			{:else if selectedTab === 'admin:documents'}
				{#await import('$lib/components/admin/Settings/Documents.svelte') then { default: AdminDocuments }}
					<AdminDocuments bind:dirty on:save={adminConfigSaveHandler} />
				{/await}
			{:else if selectedTab === 'admin:web'}
				{#await import('$lib/components/admin/Settings/WebSearch.svelte') then { default: AdminWebSearch }}
					<AdminWebSearch bind:dirty saveHandler={adminConfigSaveHandler} />
				{/await}
			{:else if selectedTab === 'admin:code-execution'}
				{#await import('$lib/components/admin/Settings/CodeExecution.svelte') then { default: AdminCodeExecution }}
					<AdminCodeExecution bind:dirty saveHandler={adminConfigSaveHandler} />
				{/await}
			{:else if selectedTab === 'admin:pipelines'}
				{#await import('$lib/components/admin/Settings/Pipelines.svelte') then { default: AdminPipelines }}
					<AdminPipelines
						bind:dirty
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:interface'}
				{#await import('$lib/components/admin/Settings/Interface.svelte') then { default: AdminInterface }}
					<AdminInterface
						bind:dirty
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:audio'}
				{#await import('$lib/components/admin/Settings/Audio.svelte') then { default: AdminAudio }}
					<AdminAudio
						bind:dirty
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:images'}
				{#await import('$lib/components/admin/Settings/Images.svelte') then { default: AdminImages }}
					<AdminImages
						bind:dirty
						on:save={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{:else if selectedTab === 'admin:db'}
				{#await import('$lib/components/admin/Settings/Database.svelte') then { default: AdminDatabase }}
					<AdminDatabase
						saveHandler={() => {
							toast.success($i18n.t('Settings saved successfully!'));
						}}
					/>
				{/await}
			{/if}
		</div>
	</div>
</Modal>
