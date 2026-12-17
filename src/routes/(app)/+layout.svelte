<script lang="ts">
	import { hasSession, getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { onMount, tick, getContext, setContext } from 'svelte';
	import type { AppLayoutContext } from '$lib/types';

	import { afterNavigate, beforeNavigate, goto, pushState, replaceState } from '$app/navigation';
	import { page } from '$app/stores';
	import { fade } from 'svelte/transition';

	import { getBackendConfig, getModels, getVersionUpdates } from '$lib/apis';
	import { getTools } from '$lib/apis/tools';
	import { getSkills } from '$lib/apis/skills';
	import { getFunctions } from '$lib/apis/functions';
	import { getFolders } from '$lib/apis/folders';
	import { getSessionUser } from '$lib/apis/auths';
	import { getBanners } from '$lib/apis/configs';
	import { getMachines } from '$lib/apis/machines';
	import { setAppFontFamily, setTextScale } from '$lib/utils/text-scale';

	import { WEBUI_VERSION, WEBUI_API_BASE_URL, WEBUI_BUILD_CHANNEL } from '$lib/constants';
	import { compareVersion } from '$lib/utils';

	import {
		config,
		user,
		settings,
		models,
		knowledge,
		tools,
		skills,
		socket,
		onSocketRestored,
		functions,
		tags,
		banners,
		showSettings,
		showChangelog,
		temporaryChat,
		machines,
		selectedMachineId,
		showSearch,
		showSidebar,
		showTabs,
		mobile,
		chatId,
		chats,
		folders,
		refreshActivity,
		refreshActiveFolders
	} from '$lib/stores';

	import Sidebar from '$lib/components/layout/Sidebar.svelte';
	import Chat from '$lib/components/chat/Chat.svelte';
	import { pageTabKey } from '$lib/components/chat/Tabs/tabs';
	import ChangelogModal from '$lib/components/ChangelogModal.svelte';
	import UserProfileModal from '$lib/components/UserProfileModal.svelte';
	import AccountPending from '$lib/components/layout/Overlay/AccountPending.svelte';
	import UpdateInfoToast from '$lib/components/layout/UpdateInfoToast.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { loadKeybindings, matchKeybinding, Shortcut } from '$lib/shortcuts';
	import { canUseTemporaryChats } from '$lib/utils/settings-access';
	import { parseSettingsPath, settingsPath } from '$lib/utils/settings-routes';

	const i18n = getContext('i18n');
	const getUserSettings = getContext<(token: string) => Promise<any>>('getUserSettings');
	let profileUserId: string | null = null;
	const appLayout = setContext<AppLayoutContext>('appLayout', {
		openProfile: (userId) => (profileUserId = userId)
	});

	let ready = false;
	let loaded = false;
	// Settings (including the admin panels) mount on first open, then stay mounted.
	let settingsRequested = false;
	$: if ($showSettings) settingsRequested = true;
	$: routeHasTabs = [
		'/(app)',
		'/(app)/c/[id]',
		'/(app)/folders/[folderId]',
		'/(app)/teams/[id]'
	].includes($page.route.id ?? '');
	$: usePageTabs = !routeHasTabs && !!pageTabKey($page.url);

	let version;
	let handledSettingsUrl = '';

	const clearChatInputStorage = () => {
		const chatInputKeys = Object.keys(localStorage).filter((key) => key.startsWith('chat-input'));
		if (chatInputKeys.length > 0) {
			chatInputKeys.forEach((key) => {
				localStorage.removeItem(key);
			});
		}
	};

	const setUserSettings = async (cb?: () => Promise<void>) => {
		const userSettings = await getUserSettings(getAccessToken());

		if (userSettings?.ui) {
			settings.set(userSettings.ui);
		}
		loadKeybindings(userSettings?.keybindings);

		setTextScale($settings?.textScale ?? 1);
		setAppFontFamily($settings?.fontFamily ?? null);

		if (cb) {
			await cb();
		}
	};

	const setModels = async () => {
		models.set(await getModels(getAccessToken()));
	};

	const refreshMachines = async () => {
		if (!$config?.features?.enable_tool_servers) {
			machines.set([]);
			return;
		}
		const userId = $user?.id;
		if (!userId || !hasSession()) return;
		const systemMachines = await getMachines(getAccessToken());
		if ($user?.id !== userId || !$config?.features?.enable_tool_servers) return;
		machines.set(
			systemMachines.map((machine) => ({
				...machine,
				url: `${WEBUI_API_BASE_URL}/machines/${machine.id}`,
				key: getAccessToken()
			}))
		);
	};

	const setBanners = async () => {
		const bannersData = await getBanners(getAccessToken());
		banners.set(bannersData);
	};

	const setTools = async () => {
		const toolsData = await getTools(getAccessToken());
		tools.set(toolsData);
	};

	const refreshAccess = async () => {
		if (!hasSession()) return;
		try {
			const sessionUser = await getSessionUser(getAccessToken());
			if (!sessionUser || !hasSession()) return;

			const hadAccess = ['user', 'admin'].includes($user?.role);
			const hasAccess = ['user', 'admin'].includes(sessionUser.role);
			if (hadAccess !== hasAccess) {
				location.href = '/';
				return;
			}

			user.set(sessionUser);
			if (!hasAccess) {
				return;
			}
			if (
				$user?.role !== 'admin' &&
				$user?.permissions?.chat?.temporary &&
				$user?.permissions?.chat?.temporary_enforced &&
				!$chatId
			) {
				temporaryChat.set(true);
			}
			const results = await Promise.allSettled([
				getBackendConfig().then((value) => config.set(value)),
				setModels(),
				setTools(),
				refreshMachines(),
				getSkills(getAccessToken()).then((value) => skills.set(value)),
				getFolders(getAccessToken())
					.catch(() => [])
					.then((value) => folders.set(value))
			]);
			for (const result of results) {
				if (result.status === 'rejected') console.error('Unable to refresh access', result.reason);
			}
		} catch (error) {
			console.error('Unable to refresh permissions', error);
		}
	};

	onMount(() => {
		const socketInstance = $socket;
		const changed = () => {
			void refreshMachines().catch((error) => console.error('Unable to refresh terminals', error));
		};
		const eventHandler = (event: { data?: { type?: string } }) => {
			if (event?.data?.type === 'machines:changed') {
				changed();
				// Tether devices also bring the user's own models and tool servers.
				void setModels().catch((error) => console.error('Unable to refresh models', error));
				void setTools().catch((error) => console.error('Unable to refresh tools', error));
			} else if (event?.data?.type === 'access:updated') void refreshAccess();
		};
		socketInstance?.on('events', eventHandler);
		const unsubscribe = onSocketRestored(changed);
		return () => {
			socketInstance?.off('events', eventHandler);
			unsubscribe();
		};
	});

	const openSettingsFromUrl = async () => {
		const requestedSettings = $page.url.searchParams.get('settings');
		if (!requestedSettings) {
			// Param handled and stripped; allow the same deep link to be
			// handled again later in this session.
			handledSettingsUrl = '';
			return;
		}

		const urlKey = `${$page.url.pathname}${$page.url.search}${$page.url.hash}`;
		if (handledSettingsUrl === urlKey) {
			return;
		}
		handledSettingsUrl = urlKey;

		const tab =
			requestedSettings.startsWith('admin:') && $user?.role !== 'admin'
				? 'general'
				: requestedSettings;
		const itemId = $page.url.searchParams.get('item');

		// Strip the params before opening: opening adds the settings address to history, and
		// this replace would otherwise overwrite it.
		const params = new URLSearchParams($page.url.searchParams);
		params.delete('settings');
		params.delete('item');
		const query = params.toString();
		await goto(`${$page.url.pathname}${query ? `?${query}` : ''}${$page.url.hash}`, {
			replaceState: true,
			noScroll: true,
			keepFocus: true
		});

		showSettings.set(itemId ? { tab, state: { id: itemId } } : tab);
	};

	// Settings has its own address. Opening it adds one history entry, switching tabs replaces
	// it, and closing steps back off it, so Back closes settings in one step.
	let settingsEntry = false;
	let settingsOpen = false;
	let stepBackPending = false;
	let leavingSettings = false;

	const syncSettingsUrl = (tab: string) => {
		const path = settingsPath(tab);
		if (settingsEntry) {
			// Keep the home page's address if a removed chat moved the page here (see below).
			if (parseSettingsPath(location.pathname) && location.pathname !== path)
				replaceState(path, { ...$page.state, settings: true });
		} else {
			pushState(path, { ...$page.state, settings: true });
			// $page only reports this push on the next history change, so record the entry now.
			settingsEntry = true;
		}
	};

	$: onSettingsEntry(!!$page.state.settings);
	const onSettingsEntry = (entry: boolean) => {
		if (entry === settingsEntry) return;
		// A page that was still loading when settings opened has now arrived under it: stay open.
		if (!entry && $showSettings && parseSettingsPath(location.pathname)) {
			replaceState('', { ...$page.state, settings: true });
			return;
		}
		settingsEntry = entry;
		if (!entry) {
			// Left the settings entry: Back, or the step back taken when settings closed.
			if (stepBackPending) stepBackPending = false;
			else if ($showSettings) showSettings.set(false);
		} else if (!$showSettings) {
			// Forward (or Back) onto a settings entry reopens it on that tab.
			showSettings.set(parseSettingsPath(location.pathname)?.tab ?? 'general');
		}
	};

	$: onSettingsOpen(!!$showSettings);
	const onSettingsOpen = (open: boolean) => {
		if (open === settingsOpen) return;
		settingsOpen = open;
		if (!open && settingsEntry && !leavingSettings) {
			// Removing the open chat moves the page under settings onto this entry, and the
			// entry behind it is that removed chat: stay here and only drop the settings state.
			if (parseSettingsPath(location.pathname)) {
				stepBackPending = true;
				history.back();
			} else {
				replaceState('', { ...$page.state, settings: false });
			}
		}
	};

	// Following a link out of settings keeps the settings entry behind it in history.
	beforeNavigate((navigation) => {
		if (navigation.type !== 'popstate' && !navigation.willUnload && settingsEntry)
			leavingSettings = true;
	});
	afterNavigate(() => {
		leavingSettings = false;
	});

	const gotoAuth = async () => {
		const currentUrl = `${$page.url.pathname}${$page.url.search}`;
		await goto(`/auth?redirect=${encodeURIComponent(currentUrl)}`);
	};

	// Chat shortcuts act on the chat that has focus, otherwise the main chat. Chat tabs sit
	// inside the main chat, so an element belongs to the nearest [data-chat] around it.
	const chatElements = <T extends HTMLElement = HTMLElement>(selector: string): T[] => {
		const chat =
			document.activeElement?.closest('[data-chat]') ??
			document.querySelector('[data-chat="main"]');
		if (chat?.querySelector('[data-main-chat-pane]')?.classList.contains('hidden')) return [];
		return [...document.querySelectorAll<T>(selector)].filter(
			(el) => !chat || el.closest('[data-chat]') === chat
		);
	};

	const chatInput = () => {
		const id = chatElements('[data-composer-id]')[0]?.dataset.composerId;
		return id ? document.getElementById(id) : null;
	};

	const navigateChat = async (direction: -1 | 1) => {
		if (!$chats?.length) return;

		const currentIndex = $chats.findIndex((chat) => chat.id === $chatId);
		const nextChat = currentIndex === -1 ? $chats[0] : $chats[currentIndex + direction];

		if (nextChat) {
			await goto(`/c/${nextChat.id}`);
		}
	};

	onMount(async () => {
		if ($user === undefined || $user === null) {
			await gotoAuth();
			return;
		}
		ready = true;
		if (!['user', 'admin'].includes($user?.role)) {
			return;
		}

		clearChatInputStorage();
		// Requested beside settings. The page is drawn once settings are in;
		// each of these shows up when it arrives.
		void setBanners().catch((e) => console.error('Failed to load banners:', e));
		// Home lists these under the composer; started now so they're in before it draws.
		if ($page.route.id === '/(app)') {
			void refreshActivity(getAccessToken());
			void refreshActiveFolders(getAccessToken());
		}
		const lists = Promise.all([
			setTools().catch((e) => console.error('Failed to load tools:', e)),
			refreshMachines().catch((e) => console.error('Failed to load machines:', e)),
			// The chat needs these to apply a model's defaults; without them here it
			// fetches them one after the other during set-up.
			getFunctions(getAccessToken())
				.then((value) => functions.set(value))
				.catch((e) => console.error('Failed to load functions:', e)),
			getSkills(getAccessToken())
				.then((value) => skills.set(value))
				.catch((e) => console.error('Failed to load skills:', e))
		]);
		const modelList = getModels(getAccessToken()).catch((e) => {
			console.error('Failed to load models:', e);
			// Loaded, with nothing to list: null would mean the list is still on its way.
			return [];
		});
		try {
			await setUserSettings();
		} catch (e) {
			console.error('Failed to load user settings:', e);
			toast.error($i18n.t('Failed to load Interface settings'));
			return;
		}

		const setupKeyboardShortcuts = () => {
			document.addEventListener('keydown', async (event) => {
				if ($settings?.keyboardShortcuts === false) {
					return;
				}

				const shortcut = matchKeybinding(event);
				if (shortcut === Shortcut.SEARCH) {
					console.log('Shortcut triggered: SEARCH');
					event.preventDefault();
					showSearch.set(!$showSearch);
				} else if (shortcut === Shortcut.NEW_CHAT) {
					console.log('Shortcut triggered: NEW_CHAT');
					event.preventDefault();
					document.getElementById('sidebar-new-chat-button')?.click();
				} else if (shortcut === Shortcut.FOCUS_INPUT) {
					console.log('Shortcut triggered: FOCUS_INPUT');
					event.preventDefault();
					(
						chatElements('[data-composer-id]')
							.map((el) => document.getElementById(el.dataset.composerId ?? ''))
							.find((el) => el?.offsetParent) ?? chatInput()
					)?.focus();
				} else if (shortcut === Shortcut.COPY_LAST_CODE_BLOCK) {
					console.log('Shortcut triggered: COPY_LAST_CODE_BLOCK');
					event.preventDefault();
					chatElements('.copy-code-button').at(-1)?.click();
				} else if (shortcut === Shortcut.COPY_LAST_RESPONSE) {
					console.log('Shortcut triggered: COPY_LAST_RESPONSE');
					event.preventDefault();
					chatElements('.copy-response-button').at(-1)?.click();
				} else if (shortcut === Shortcut.TOGGLE_SIDEBAR) {
					console.log('Shortcut triggered: TOGGLE_SIDEBAR');
					event.preventDefault();
					showSidebar.set(!$showSidebar);
				} else if (shortcut === Shortcut.NAVIGATE_CHAT_UP) {
					console.log('Shortcut triggered: NAVIGATE_CHAT_UP');
					event.preventDefault();
					await navigateChat(-1);
				} else if (shortcut === Shortcut.NAVIGATE_CHAT_DOWN) {
					console.log('Shortcut triggered: NAVIGATE_CHAT_DOWN');
					event.preventDefault();
					await navigateChat(1);
				} else if (shortcut === Shortcut.TOGGLE_CONTROLS) {
					console.log('Shortcut triggered: TOGGLE_CONTROLS');
					event.preventDefault();
					showTabs.set(!$showTabs);
				} else if (shortcut === Shortcut.DELETE_CHAT) {
					console.log('Shortcut triggered: DELETE_CHAT');
					event.preventDefault();
					chatElements('#delete-chat-button')[0]?.click();
				} else if (shortcut === Shortcut.OPEN_SETTINGS) {
					console.log('Shortcut triggered: OPEN_SETTINGS');
					event.preventDefault();
					showSettings.set(!$showSettings);
				} else if (shortcut === Shortcut.SHOW_SHORTCUTS) {
					console.log('Shortcut triggered: SHOW_SHORTCUTS');
					event.preventDefault();
					showSettings.set('shortcuts');
				} else if (shortcut === Shortcut.OPEN_MODEL_SELECTOR) {
					console.log('Shortcut triggered: OPEN_MODEL_SELECTOR');
					event.preventDefault();
					chatElements('#model-selector-model-button')[0]?.click();
				} else if (shortcut === Shortcut.NEW_TEMPORARY_CHAT) {
					console.log('Shortcut triggered: NEW_TEMPORARY_CHAT');
					event.preventDefault();
					if (!canUseTemporaryChats({ user: $user, config: null })) {
						return;
					}
					const temporary = !$temporaryChat;
					await goto('/');
					setTimeout(() => appLayout.initNewChat?.({ temporary }), 0);
				} else if (shortcut === Shortcut.GENERATE_MESSAGE_PAIR) {
					console.log('Shortcut triggered: GENERATE_MESSAGE_PAIR');
					event.preventDefault();
					chatElements('.generate-message-pair-button')[0]?.click();
				} else if (shortcut === Shortcut.ALLOW_TOOL_CALL) {
					const button = chatElements<HTMLButtonElement>('.tool-call-allow-button')
						.reverse()
						.find((el) => !el.disabled);
					if (button) {
						console.log('Shortcut triggered: ALLOW_TOOL_CALL');
						event.preventDefault();
						button.click();
					}
				} else if (shortcut === Shortcut.DENY_TOOL_CALL) {
					const button = chatElements<HTMLButtonElement>('.tool-call-deny-button')
						.reverse()
						.find((el) => !el.disabled);
					if (button) {
						console.log('Shortcut triggered: DENY_TOOL_CALL');
						event.preventDefault();
						button.click();
					}
				} else if (
					shortcut === Shortcut.REGENERATE_RESPONSE &&
					document.activeElement === chatInput()
				) {
					console.log('Shortcut triggered: REGENERATE_RESPONSE');
					event.preventDefault();
					chatElements('.regenerate-response-button').at(-1)?.click();
				}
			});
		};
		setupKeyboardShortcuts();

		if ($user?.role === 'admin' && ($settings?.showChangelog ?? true)) {
			showChangelog.set($settings?.version !== $config.version);
		}

		// Check for version updates
		if (
			WEBUI_BUILD_CHANNEL === 'main' &&
			$user?.role === 'admin' &&
			$config?.features?.enable_version_update_check
		) {
			// Check if the user has dismissed the update toast in the last 24 hours
			if (localStorage.dismissedUpdateToast) {
				const dismissedUpdateToast = new Date(Number(localStorage.dismissedUpdateToast));
				const now = new Date();

				if (now - dismissedUpdateToast > 24 * 60 * 60 * 1000) {
					checkForVersionUpdates();
				}
			} else {
				checkForVersionUpdates();
			}
		}
		// Persist showTabs: track open/close state separately from saved size
		// chatControlsSize always retains the last width for openPane()
		await showTabs.set(!$mobile ? localStorage.showTabs === 'true' : false);
		showTabs.subscribe((value) => {
			localStorage.showTabs = value ? 'true' : 'false';
		});

		await tick();

		loaded = true;

		await lists;
		// selectedTerminalId is the former key.
		const storedMachineId = localStorage.selectedMachineId ?? localStorage.selectedTerminalId;
		delete localStorage.selectedTerminalId;
		if (storedMachineId) localStorage.selectedMachineId = storedMachineId;
		// Older tabs could save a missing machine as "undefined".
		if (localStorage.selectedMachineId === 'undefined') delete localStorage.selectedMachineId;
		selectedMachineId.set(
			$config?.features?.enable_tool_servers ? (localStorage.selectedMachineId ?? null) : null
		);

		// Set last: the chat sets itself up once the model list is in, and that set-up
		// reads tools, machines and the selected machine as well.
		models.set(await modelList);
	});

	// `$page.url` must be referenced here: `$:` only tracks variables used in
	// the statement itself, and reads inside openSettingsFromUrl don't count —
	// without it, client-side navigations to `?settings=...` are never handled.
	$: if (loaded && $page.url) {
		void openSettingsFromUrl();
	}

	$: if (ready && ($user === undefined || $user === null)) {
		void gotoAuth();
	}

	const checkForVersionUpdates = async () => {
		version = await getVersionUpdates(getAccessToken()).catch((error) => {
			return {
				current: WEBUI_VERSION,
				latest: null
			};
		});
	};
</script>

{#if settingsRequested}
	{#await import('$lib/components/chat/SettingsModal.svelte') then { default: SettingsModal }}
		<SettingsModal bind:show={$showSettings} onTabChange={syncSettingsUrl} />
	{/await}
{/if}
<ChangelogModal bind:show={$showChangelog} />
<UserProfileModal bind:userId={profileUserId} />

{#if WEBUI_BUILD_CHANNEL === 'main' && version && compareVersion(version.latest, version.current) && ($settings?.showUpdateToast ?? true)}
	<div class=" absolute bottom-8 end-8 z-50" in:fade={{ duration: 100 }}>
		<UpdateInfoToast
			{version}
			on:close={() => {
				localStorage.setItem('dismissedUpdateToast', Date.now().toString());
				version = null;
			}}
		/>
	</div>
{/if}

{#if $user}
	<div class="app relative">
		<div
			class=" text-base-700 dark:text-base-100 bg-base-0 dark:bg-base-900 h-screen max-h-[100dvh] overflow-auto flex flex-row justify-end"
		>
			{#if !['user', 'admin'].includes($user?.role)}
				<AccountPending />
			{:else}
				<Sidebar />

				{#if loaded}
					<main class="contents" inert={$mobile && $showSidebar}>
						<div id="main-content" tabindex="-1" class="sr-only start-0 top-0"></div>
						{#if routeHasTabs || usePageTabs}
							<Chat
								initialPage={usePageTabs
									? $page.url.pathname + $page.url.search + $page.url.hash
									: ''}
							/>
						{/if}
						{#if !usePageTabs}<slot />{/if}
					</main>
				{:else}
					<div
						class="w-full flex-1 h-full flex items-center justify-center {$showSidebar
							? '  md:max-w-[calc(100%-var(--sidebar-width))]'
							: ' '}"
					>
						<Spinner className="size-5" />
					</div>
				{/if}
			{/if}
		</div>
	</div>
{/if}

<style>
	.loading {
		display: inline-block;
		clip-path: inset(0 1ch 0 0);
		animation: l 1s steps(3) infinite;
		letter-spacing: -0.5px;
	}

	@keyframes l {
		to {
			clip-path: inset(0 -1ch 0 0);
		}
	}

	pre[class*='language-'] {
		position: relative;
		overflow: auto;

		/* make space  */
		margin: 0.3125rem 0;
		padding: 1.75rem 0 1.75rem 1rem;
		border-radius: 0.625rem;
	}

	pre[class*='language-'] button {
		position: absolute;
		top: 0.3125rem;
		right: 0.3125rem;

		font-size: 0.9rem;
		padding: 0.15rem;
		background-color: #828282;

		border: ridge 1px #7b7b7c;
		border-radius: 0.3125rem;
		text-shadow: #c4c4c4 0 0 2px;
	}

	pre[class*='language-'] button:hover {
		cursor: pointer;
		background-color: #bcbabb;
	}
</style>
