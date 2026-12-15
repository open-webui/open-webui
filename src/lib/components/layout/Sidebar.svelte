<script lang="ts">
	import { toast } from 'svelte-sonner';
	import equal from 'fast-deep-equal';
	import Sortable from 'sortablejs';

	import { goto } from '$app/navigation';
	import type { AppLayoutContext } from '$lib/types';
	import { pageTabKey } from '$lib/components/chat/Tabs/tabs';
	import { page } from '$app/stores';
	import {
		user,
		chats,
		settings,
		chatId,
		tags,
		folders as _folders,
		showSidebar,
		showTabs,
		showSearch,
		mobile,
		pinnedChats,
		pinnedNotes,
		channels,
		teams,
		socket,
		onSocketRestored,
		config,
		machines,
		canUseArtifacts,
		canUseCanvas,
		visiblePinnedModels,
		visibleControls,
		selectedFolder,
		WEBUI_NAME,
		sidebarWidth
	} from '$lib/stores';
	import {
		allLoaded,
		loadNextChatListPage,
		refreshChatList,
		refreshFolderChatLists,
		refreshSidebar,
		registerFolderRefreshHandler,
		setAllChatsRead,
		setChatActive,
		setChatReadAt,
		chatListView,
		setChatListView
	} from '$lib/stores/chatList';
	import {
		folderStates,
		markFolderChatsDirty,
		updateFolderChatLists,
		updateFolderDetails,
		removeFolderState
	} from '$lib/stores/folderStates';
	import { onMount, getContext, setContext, tick, onDestroy } from 'svelte';
	import { writable } from 'svelte/store';

	const i18n: any = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');
	// Preserve the former app sidebar label for i18n extraction.
	// t('App navigation')

	$: canImportChats = $user?.role === 'admin' || ($user?.permissions?.chat?.import ?? true);

	import {
		getAllTags,
		toggleChatPinnedStatusById,
		getChatById,
		updateChatFolderIdById,
		importChats,
		deleteAllChats,
		archiveChatById,
		deleteChatById,
		getChatListBySearchText,
		markChatsRead
	} from '$lib/apis/chats';
	import {
		createNewFolder,
		getFolders,
		getSharedFolders,
		updateFolderParentIdById
	} from '$lib/apis/folders';
	import { createNewNote, getPinnedNoteList, toggleNotePinnedStatusById } from '$lib/apis/notes';
	import { updateUserSettings } from '$lib/apis/users';
	import { placeInSection, saveFolderListSettings } from '$lib/utils/folderSections';
	import { v4 as uuidv4 } from 'uuid';
	import { createNoteHandler } from '$lib/components/notes/utils';
	import { WEBUI_API_BASE_URL, WEBUI_BASE_URL } from '$lib/constants';

	import InboxButton from './InboxButton.svelte';
	import InboxHost from './InboxHost.svelte';
	import InboxPanel from './InboxPanel.svelte';
	let inboxHost: InboxHost;
	let inboxPanel: InboxPanel;
	$: inboxOpened =
		$config?.features?.enable_notifications &&
		!!$page.state.inbox &&
		$page.state.inboxUserId === $user?.id;
	import InboxBadge from './InboxBadge.svelte';
	import { inboxCount } from '$lib/stores/inbox';
	import UserMenu from './Sidebar/UserMenu.svelte';
	import ChatItem from './Sidebar/ChatItem.svelte';
	import Spinner from '../common/Spinner.svelte';
	import Loader from '../common/Loader.svelte';
	import Folder from '../common/Folder.svelte';
	import NewFolderAlt from '../icons/NewFolderAlt.svelte';
	import FolderOpen from '../icons/FolderOpen.svelte';
	import SidebarSection from './Sidebar/Section.svelte';
	import Tooltip from '../common/Tooltip.svelte';
	import Folders from './Sidebar/Folders.svelte';
	import SharedFolderItem from './Sidebar/SharedFolderItem.svelte';
	import { getChannels, createNewChannel } from '$lib/apis/channels';
	import { getJoinableTeams, getTeams, updateTeamById, type Team } from '$lib/apis/teams';
	import TeamModal from '$lib/components/teams/TeamModal.svelte';
	import AddTeamMenu from '$lib/components/teams/AddTeamMenu.svelte';
	import TeamItem from './Sidebar/TeamItem.svelte';
	import ChannelModal from './Sidebar/ChannelModal.svelte';
	import ChannelItem from './Sidebar/ChannelItem.svelte';
	import SearchModal from './SearchModal.svelte';
	import FolderModal from './Sidebar/Folders/FolderModal.svelte';
	import OpenDirectoryModal from './Sidebar/Folders/OpenDirectoryModal.svelte';
	import PinnedModelList from './Sidebar/PinnedModelList.svelte';
	import PinnedNoteList from './Sidebar/PinnedNoteList.svelte';
	import CalendarIcon from './Sidebar/icons/Calendar.svelte';
	import ClockIcon from './Sidebar/icons/Clock.svelte';
	import CodeIcon from './Sidebar/icons/Code.svelte';
	import EditPencilIcon from './Sidebar/icons/EditPencil.svelte';
	import TaskListIcon from '$lib/components/icons/TaskList.svelte';
	import NotesIcon from './Sidebar/icons/Notes.svelte';
	import SearchIcon from './Sidebar/icons/Search.svelte';
	import Sidebar from '../icons/Sidebar.svelte';
	import WorkspaceIcon from './Sidebar/icons/Workspace.svelte';
	import HotkeyHint from '../common/HotkeyHint.svelte';
	import Dropdown from '../common/Dropdown.svelte';
	import DropdownMenu from '../common/DropdownMenu.svelte';
	import CheckIcon from '../icons/Check.svelte';
	import ChevronRight from '../icons/ChevronRight.svelte';
	import DropdownSub from '../common/DropdownSub.svelte';
	import ArchiveBoxIcon from '../icons/ArchiveBox.svelte';
	import GarbageBinIcon from '../icons/GarbageBin.svelte';
	import XMarkIcon from '../icons/XMark.svelte';
	import ConfirmDialog from '../common/ConfirmDialog.svelte';
	import MoreHorizontalIcon from './Sidebar/icons/MoreHorizontal.svelte';
	import EyeSlashIcon from '../icons/EyeSlash.svelte';
	import PlusIcon from './Sidebar/icons/Plus.svelte';
	import MobileSwipePanel from '../common/MobileSwipePanel.svelte';

	const DEFAULT_PINNED_ITEMS = ['library', 'workspace'];
	// Notes and Canvas became one Library item: a saved pin of either is a pin of Library.
	const toLibrary = (items: string[]) => [
		...new Set(items.map((id) => (id === 'notes' || id === 'canvas' ? 'library' : id)))
	];
	const SIDEBAR_SECTIONS = ['teams', 'models', 'notes', 'channels', 'folders', 'chats'];

	let scrollTop = 0;

	let navElement: HTMLDivElement;
	let openSidebarButton: HTMLButtonElement;
	let closeSidebarButton: HTMLButtonElement;
	let shiftKey = false;

	let selectedChatId = null;
	const selectedChatIds = writable(new Set<string>());
	const selectionBusy = writable(false);
	let selectionAnchor: string | null = null;
	const chatSelection = {
		ids: selectedChatIds,
		busy: selectionBusy,
		setAnchor(id: string) {
			if (!$selectionBusy) selectionAnchor = id;
		},
		clear() {
			if ($selectionBusy) return;
			selectedChatIds.set(new Set());
			selectionAnchor = null;
		},
		select(id: string, shift = false) {
			if ($selectionBusy) return;
			const visible = [
				...new Set(
					Array.from(navElement?.querySelectorAll<HTMLElement>('[data-sidebar-chat-id]') ?? [])
						.filter(
							(element) =>
								element.getClientRects().length > 0 &&
								element.dataset.sidebarChatReadonly !== 'true'
						)
						.map((element) => element.dataset.sidebarChatId!)
				)
			];
			const index = visible.indexOf(id);
			if (index < 0) return;
			const next = new Set([...$selectedChatIds].filter((id) => visible.includes(id)));
			const remove = next.has(id);
			const start = selectionAnchor === null ? -1 : visible.indexOf(selectionAnchor);
			if (shift && !remove && start >= 0) {
				for (const id of visible.slice(Math.min(start, index), Math.max(start, index) + 1)) {
					next.add(id);
				}
			} else if (remove) {
				next.delete(id);
			} else {
				next.add(id);
			}
			if (!shift || start < 0) selectionAnchor = id;
			selectedChatIds.set(next);
		}
	};
	let showDeleteSelectedConfirm = false;
	let deleteSelectedIds: string[] = [];
	$: canDeleteChats = $user?.role === 'admin' || ($user?.permissions?.chat?.delete ?? true);
	setContext('sidebar-chat-selection', chatSelection);

	// Keeps the selection bar's aria-labels in the i18n catalogs; the parser misses them in the markup.
	// $i18n.t('Archive selected chats')
	// $i18n.t('Delete selected chats')
	const applySelectedChatAction = async (action: 'archive' | 'delete', ids: string[]) => {
		if ($selectionBusy || ids.length === 0 || (action === 'delete' && !canDeleteChats)) return;
		selectionBusy.set(true);
		const succeeded = new Set<string>();
		try {
			for (const id of ids) {
				try {
					const result = await (action === 'archive' ? archiveChatById : deleteChatById)(
						localStorage.token,
						id
					);
					if (!result) throw new Error('Chat action failed');
					updateFolderChatLists({ id }, undefined, true);
					succeeded.add(id);
				} catch (error) {
					console.error(`Failed to ${action} chat:`, error);
				}
			}
			selectedChatIds.update(
				(selected) => new Set([...selected].filter((id) => !succeeded.has(id)))
			);
			if (succeeded.size > 0) {
				// $i18n.t('{{count}} chats archived.', { count })
				// $i18n.t('{{count}} chats deleted.', { count })
				toast.success(
					$i18n.t(action === 'archive' ? '{{count}} chats archived.' : '{{count}} chats deleted.', {
						count: succeeded.size
					})
				);
				if (succeeded.has($chatId)) {
					await goto('/');
					chatId.set('');
				}
				await Promise.all([
					refreshSidebar(localStorage.token),
					...(action === 'delete'
						? [getAllTags(localStorage.token).then((value) => tags.set(value))]
						: [])
				]);
			}
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			if (succeeded.size < ids.length) {
				toast.error(
					$i18n.t('Could not update {{count}} chats. They remain selected so you can try again.', {
						count: ids.length - succeeded.size
					})
				);
			}
			selectionBusy.set(false);
			if ($selectedChatIds.size === 0) chatSelection.clear();
		}
	};

	// Follow chatId changes on navigation; preserve the click's optimistic highlight until chatId catches up.
	$: selectedChatId = $chatId || null;

	let showCreateChannel = false;

	// Pagination variables
	let chatListLoading = false;
	let chatListReady = false;
	// Read pagination state when the shared list publishes its rows.
	$: allChatsLoaded = $chats !== null && allLoaded;

	let showCreateFolderModal = false;

	let showOpenDirectory = false;
	// A machine per chat or model has no one directory to open.
	$: directoryMachines = $config?.features?.enable_tool_servers
		? ($machines ?? []).filter(
				(machine) => machine.id && machine.scope !== 'chat' && machine.scope !== 'model'
			)
		: [];

	let showPinnedModels = true;
	let showPinnedNotes = false;
	let showChannels = false;
	let showTeams = true;
	let showArchivedTeams = false;
	// Public teams the user can join, listed in the Teams section's + menu.
	let joinableTeams: Team[] = [];
	// Teams joined since the last load (from a team's page) drop out without another request.
	$: browsableTeams = joinableTeams.filter((team) => !$teams.some((mine) => mine.id === team.id));
	// Archived teams leave the tree; their sub-teams are archived first, so none are left orphaned.
	$: activeTeams = $teams.filter((team) => !team.archived_at);
	$: archivedTeams = $teams.filter((team) => team.archived_at);
	let showCreateTeam = false;
	$: channelGroups = [
		$channels.filter((channel) => channel.type !== 'group' && channel.type !== 'dm'),
		$channels.filter((channel) => channel.type === 'group'),
		$channels.filter((channel) => channel.type === 'dm')
	].filter((group) => group.length > 0);
	let showFolders = false;
	let showFoldersMenu = false;
	// Sections of the user's own in the folder list
	$: folderSections = $settings?.folderSections ?? [];
	let renamingSectionId: string | null = null;

	const createFolderSection = async () => {
		const section = { id: uuidv4(), name: $i18n.t('New section'), folderIds: [] };
		showFolders = true;
		await saveFolderListSettings({ folderSections: [...folderSections, section] });
		if (showFolders) renamingSectionId = section.id;
	};

	// Machines with top-level folders, the only ones worth filtering by
	$: folderMachineIds = [
		...new Set(
			Object.values(folders)
				.filter((folder) => folder.machine_id && !folder.parent_id)
				.map((folder) => folder.machine_id as string)
		)
	];
	$: folderListMenus = [
		{
			label: $i18n.t('Owner'),
			key: 'folderOwner',
			choices: [
				{ value: 'all', label: $i18n.t('All') },
				{ value: 'yours', label: $i18n.t('Yours') },
				{ value: 'shared', label: $i18n.t('Shared') }
			]
		},
		...(folderMachineIds.length
			? [
					{
						label: $i18n.t('Machine'),
						key: 'folderMachine',
						choices: [
							{ value: 'all', label: $i18n.t('All') },
							{ value: 'none', label: $i18n.t('None') },
							...folderMachineIds.map((id) => ({
								value: id,
								label: ($machines ?? []).find((machine) => machine.id === id)?.name || id
							}))
						]
					}
				]
			: []),
		{
			label: $i18n.t('Group by'),
			key: 'folderGroup',
			choices: [
				// Your own layout: sections and manual order
				{ value: 'none', label: $i18n.t('Default') },
				{ value: 'owner', label: $i18n.t('Owner') },
				...(folderMachineIds.length ? [{ value: 'machine', label: $i18n.t('Machine') }] : [])
			]
		},
		{
			label: $i18n.t('Sort by'),
			key: 'folderSort',
			choices: [
				{ value: 'manual', label: $i18n.t('Manual') },
				{ value: 'name', label: $i18n.t('Name') },
				{ value: 'updated_at', label: $i18n.t('Last activity') },
				{ value: 'created_at', label: $i18n.t('Created') }
			]
		}
	] as const;

	const setFolderListView = (key: (typeof folderListMenus)[number]['key'], value: string) => {
		settings.set({ ...$settings, [key]: value });
		updateUserSettings(localStorage.token, { ui: { [key]: value } }).catch((error) =>
			toast.error(`${error}`)
		);
	};
	let showChatsMenu = false;
	$: chatListMenus = [
		{
			label: $i18n.t('Status'),
			key: 'status',
			choices: [
				{ value: 'active', label: $i18n.t('Active') },
				{ value: 'archived', label: $i18n.t('Archived') },
				{ value: 'all', label: $i18n.t('All') }
			]
		},
		{
			label: $i18n.t('Sort by'),
			key: 'sortBy',
			choices: [
				{ value: 'updated_at', label: $i18n.t('Last activity') },
				{ value: 'created_at', label: $i18n.t('Created') }
			]
		}
	] as const;

	let folders: Record<string, any> = {};
	type SelectedSidebarFolder = { id: string } | null;
	let folderRegistry: Record<
		string,
		{
			setFolderItems?: (append?: boolean, refresh?: boolean) => unknown;
			setChatActive?: (chatId: string, active: boolean, pendingApproval: boolean) => boolean;
			setChatReadAt?: (chatId: string, lastReadAt: number) => boolean;
			setAllChatsRead?: () => unknown;
		}
	> = {};

	let newFolderId = null;

	let sharedFolders: any[] = [];

	let loadedFolderId: string | null = null;
	$: if ($selectedFolder?.id) {
		const id = $selectedFolder.id;
		const details = $folderStates[id]?.details;
		if (details) {
			loadedFolderId = id;
			const display = {
				name: details.name,
				meta: details.meta,
				write_access: details.write_access,
				access_grants: details.access_grants
			};
			const current = {
				name: $selectedFolder.name,
				meta: $selectedFolder.meta,
				write_access: $selectedFolder.write_access,
				access_grants: $selectedFolder.access_grants
			};
			if (!equal(display, current)) selectedFolder.set({ ...$selectedFolder, ...display });
		} else if (!$folderStates[id] && loadedFolderId === id) {
			selectedFolder.set(null);
			if ($page.url.pathname.startsWith('/folders/')) void goto('/');
		}
	} else loadedFolderId = null;

	const initSelectedFolderChats = (folder: SelectedSidebarFolder) => {
		if (!folder?.id) {
			return;
		}

		folderRegistry[folder.id]?.setFolderItems?.(false, false);
	};

	// New Chat and Search are always shown; a saved order without them puts them first.
	$: savedPinnedItems = toLibrary($settings?.pinnedMenuItems ?? DEFAULT_PINNED_ITEMS);
	$: pinnedItems = [
		...['newChat', 'search'].filter((id) => !savedPinnedItems.includes(id)),
		...savedPinnedItems
	];

	$: isMenuItemVisible = (id) => {
		switch (id) {
			case 'library':
				return (
					(($config?.features?.enable_notes ?? false) &&
						($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true))) ||
					$canUseCanvas ||
					$canUseArtifacts
				);
			case 'workspace':
				return (
					$user?.role === 'admin' ||
					$user?.permissions?.workspace?.models ||
					$user?.permissions?.workspace?.knowledge ||
					$user?.permissions?.workspace?.prompts ||
					$user?.permissions?.workspace?.tools ||
					$user?.permissions?.workspace?.skills
				);
			case 'automations':
				return (
					$config?.features?.enable_automations &&
					($user?.role === 'admin' || $user?.permissions?.features?.automations)
				);
			case 'calendar':
				return (
					$config?.features?.enable_calendar &&
					($user?.role === 'admin' || $user?.permissions?.features?.calendar)
				);
			case 'tasks':
				return canUseTasks;
			case 'playground':
				return $user?.role === 'admin';
			default:
				return false;
		}
	};

	// Reactive so labels re-render on language change: the template calls it untracked.
	$: getMenuItemMeta = (id) => {
		const items = {
			library: { label: $i18n.t('Library'), href: '/library', iconType: 'library' },
			workspace: { label: $i18n.t('Workspace'), href: '/workspace', iconType: 'workspace' },
			automations: { label: $i18n.t('Automations'), href: '/automations', iconType: 'automations' },
			calendar: { label: $i18n.t('Calendar'), href: '/calendar', iconType: 'calendar' },
			tasks: { label: $i18n.t('Tasks'), href: '/tasks', iconType: 'tasks' },
			playground: { label: $i18n.t('Playground'), href: '/playground', iconType: 'playground' }
		};
		return items[id];
	};

	const initPinnedMenuSortable = () => {
		const el = document.getElementById('pinned-menu-items-list');
		if (el && !$mobile) {
			new Sortable(el, {
				animation: 150,
				onUpdate: async (event) => {
					const itemId = event.item.dataset.id;
					const newIndex = event.newIndex;
					const current = [...pinnedItems];
					const oldIndex = current.indexOf(itemId);
					current.splice(oldIndex, 1);
					current.splice(newIndex, 0, itemId);
					settings.set({ ...$settings, pinnedMenuItems: current });
					await updateUserSettings(localStorage.token, { ui: { pinnedMenuItems: current } });
				}
			});
		}
	};

	// A saved order wins; a section it doesn't know yet (a new one, like Teams) takes its default place.
	$: sectionOrder = SIDEBAR_SECTIONS.reduce(
		(order, id, index) =>
			order.includes(id) ? order : [...order.slice(0, index), id, ...order.slice(index)],
		($settings?.sidebarSectionOrder ?? []).filter((id) => SIDEBAR_SECTIONS.includes(id))
	);

	let sectionLabels: Record<string, string>;
	$: sectionLabels = {
		teams: $i18n.t('Teams'),
		models: $i18n.t('Models'),
		notes: $i18n.t('Notes'),
		channels: $i18n.t('Channels'),
		folders: $i18n.t('Folders'),
		chats: $i18n.t('Chats')
	};

	$: hiddenSections = $settings?.sidebarSectionHidden ?? [];
	$: visibleSections = availableSections.filter((id) => !hiddenSections.includes(id));
	$: if (!visibleSections.includes('folders')) showFoldersMenu = false;
	$: if (!visibleSections.includes('chats')) showChatsMenu = false;

	const toggleSection = async (id: string) => {
		const next = hiddenSections.includes(id)
			? hiddenSections.filter((hidden) => hidden !== id)
			: [...hiddenSections, id];
		settings.set({ ...$settings, sidebarSectionHidden: next });
		await updateUserSettings(localStorage.token, { ui: { sidebarSectionHidden: next } });
	};

	$: availableSections = sectionOrder.filter((id) => {
		switch (id) {
			case 'models':
				return $visiblePinnedModels.length > 0;
			case 'notes':
				return (
					($config?.features?.enable_notes ?? false) &&
					($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true)) &&
					$pinnedNotes.length > 0
				);
			case 'channels':
				return (
					$config?.features?.enable_channels &&
					($user?.role === 'admin' || ($user?.permissions?.features?.channels ?? true))
				);
			case 'teams':
				return canUseTeams && ($teams.length > 0 || browsableTeams.length > 0 || canCreateTeams);
			case 'folders':
				return (
					$config?.features?.enable_folders &&
					($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true))
				);
			default:
				return true;
		}
	});

	const sortableSections = (node: HTMLElement) => {
		if ($mobile) return;
		const sortable = new Sortable(node, {
			forceFallback: true,
			fallbackOnBody: true,
			fallbackTolerance: 4,
			ghostClass: 'opacity-40',
			draggable: '[data-section-id]',
			dataIdAttr: 'data-section-id',
			handle: '[data-section-handle]',
			onEnd: async ({ item, from, oldIndex, newIndex }) => {
				if (oldIndex === newIndex) return;
				const visibleOrder = sortable.toArray();
				// Put the node back so Svelte's keyed each does the move.
				from.insertBefore(item, from.children[oldIndex + (oldIndex < newIndex ? 0 : 1)] ?? null);

				// Hidden sections keep their slots; visible ones fill the rest in the new order.
				const queue = [...visibleOrder];
				const next = sectionOrder.map((id) => (visibleOrder.includes(id) ? queue.shift() : id));
				settings.set({ ...$settings, sidebarSectionOrder: next });
				await updateUserSettings(localStorage.token, { ui: { sidebarSectionOrder: next } });
			}
		});
		return { destroy: () => sortable.destroy() };
	};

	$: initSelectedFolderChats($selectedFolder as SelectedSidebarFolder);

	const initFolders = async () => {
		if ($config?.features?.enable_folders === false) {
			return;
		}

		const [folderList, sharedFolderList] = await Promise.all([
			getFolders(localStorage.token).catch((error) => {
				return [];
			}),
			getSharedFolders(localStorage.token).catch((error) => {
				return [];
			})
		]);
		_folders.set(folderList.sort((a, b) => b.updated_at - a.updated_at));

		sharedFolders = sharedFolderList;
		const folderMap: Record<string, any> = {};

		// First pass: Initialize all folder entries
		for (const folder of folderList) {
			// Ensure folder is added to folders with its data
			folderMap[folder.id] = { ...(folderMap[folder.id] || {}), ...folder };

			if (newFolderId && folder.id === newFolderId) {
				folderMap[folder.id].new = true;
				newFolderId = null;
			}
		}

		// Second pass: Tie child folders to their parents
		for (const folder of folderList) {
			if (folder.parent_id) {
				// Ensure the parent folder is initialized if it doesn't exist
				if (!folderMap[folder.parent_id]) {
					folderMap[folder.parent_id] = {}; // Create a placeholder if not already present
				}

				// Initialize childrenIds array if it doesn't exist and add the current folder id
				folderMap[folder.parent_id].childrenIds = folderMap[folder.parent_id].childrenIds
					? [...folderMap[folder.parent_id].childrenIds, folder.id]
					: [folder.id];

				// Recently updated folders get the front seats.
				folderMap[folder.parent_id].childrenIds.sort((a, b) => {
					return folderMap[b].updated_at - folderMap[a].updated_at;
				});
			}
		}

		// Merge shared folders into the same structure
		for (const sf of sharedFolders) {
			if (folderMap[sf.id]) {
				folderMap[sf.id].showOwnerInfo = true;
				continue;
			}
			folderMap[sf.id] = { ...sf, shared: true };
		}

		// Build parent-child relationships for shared folders
		for (const sf of sharedFolders) {
			if (folderMap[sf.id]?.shared && sf.parent_id && folderMap[sf.parent_id]) {
				folderMap[sf.parent_id].childrenIds = folderMap[sf.parent_id].childrenIds
					? [...new Set([...folderMap[sf.parent_id].childrenIds, sf.id])]
					: [sf.id];
			}
		}

		folders = folderMap;
	};

	const createFolder = async ({ name, data, meta, parent_id }: any) => {
		name = name?.trim();
		if (!name) {
			toast.error($i18n.t('Folder name cannot be empty.'));
			return;
		}

		// Check sibling names before adding another folder called "New folder".
		const siblings = Object.values(folders).filter((folder) => folder.parent_id === parent_id);
		if (siblings.find((folder) => folder.name.toLowerCase() === name.toLowerCase())) {
			// Same name? Issue a numbered sequel.
			let i = 1;
			while (
				siblings.find((folder) => folder.name.toLowerCase() === `${name} ${i}`.toLowerCase())
			) {
				i++;
			}

			name = `${name} ${i}`;
		}

		const res = await createNewFolder(localStorage.token, {
			name,
			data,
			meta,
			parent_id
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			// newFolderId = res.id;
			await initFolders();
			showFolders = true;
		}
		return res;
	};

	// Opens the folder on a machine's directory, or makes one named after it.
	const openDirectory = async (machineId: string, directory: string) => {
		const owned = await getFolders(localStorage.token).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!owned) return false;

		// Browsing ends a path with a slash; cloning and typing may not.
		const trim = (path: string) => path.replace(/\/+$/, '');
		const folder =
			owned.find(
				(folder: any) =>
					folder.machine_id === machineId &&
					folder.directory &&
					trim(folder.directory) === trim(directory)
			) ??
			(await createFolder({
				name: directory.split('/').filter(Boolean).at(-1) ?? directory,
				data: { machine_id: machineId, working_directory: directory },
				parent_id: null
			}));
		if (!folder) return false;
		await goto(`/folders/${folder.id}`);
		closeMobileSidebar();
		return true;
	};

	// Only fetch channels if the feature is enabled and user has permission
	$: canUseChannels =
		$config?.features?.enable_channels &&
		($user?.role === 'admin' || ($user?.permissions?.features?.channels ?? true));
	$: if (canUseChannels) initChannels();

	const initChannels = async () => {
		if (!canUseChannels) {
			return;
		}

		const res = await getChannels(localStorage.token).catch((error) => {
			return null;
		});

		if (res) {
			channels.set(res);
		}
	};

	$: canUseTeams = $config?.features?.enable_teams ?? false;
	// Tasks live in folders, so they need folders too.
	$: canUseTasks =
		($config?.features?.enable_tasks ?? false) &&
		($config?.features?.enable_folders ?? true) &&
		($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true));
	$: canCreateTeams =
		canUseTeams && ($user?.role === 'admin' || ($user?.permissions?.features?.teams ?? false));
	$: if (canUseTeams) initTeams();

	const initTeams = async () => {
		if (!canUseTeams) return;
		// The store keeps archived teams too, for the sidebar's Archived list; pickers leave them out.
		const [active, archived, joinable] = await Promise.all([
			getTeams(localStorage.token).catch(() => null),
			getTeams(localStorage.token, true).catch(() => []),
			getJoinableTeams(localStorage.token).catch(() => [])
		]);
		if (active) teams.set([...active, ...(archived ?? [])]);
		joinableTeams = joinable ?? [];
	};

	const moveTeam = async (id: string, parentId: string | null) => {
		const team = $teams.find((item) => item.id === id);
		if (!team) return;
		const res = await updateTeamById(localStorage.token, id, {
			name: team.name,
			description: team.description,
			parent_id: parentId
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (res) await initTeams();
	};

	const initChatList = async () => {
		// Mark the chat list as loading while tags, pinned notes, and chats refresh.
		console.log('initChatList');
		chatListReady = false;

		await Promise.all([
			(async () => {
				console.log('Init tags');
				const _tags = await getAllTags(localStorage.token);
				tags.set(_tags);
			})(),
			(async () => {
				if (
					$config?.features?.enable_notes &&
					($user?.role === 'admin' || ($user?.permissions?.features?.notes ?? true))
				) {
					console.log('Init pinned notes');
					const _pinnedNotes = await getPinnedNoteList(localStorage.token).catch(() => []);
					pinnedNotes.set(_pinnedNotes);
				}
			})(),
			(async () => {
				console.log('Init chat list');
				await refreshChatRows();
			})()
		]);
	};

	const initSidebarData = async () => {
		await initChatList();
	};

	const refreshChatRows = async () => {
		markFolderChatsDirty();
		const [result] = await Promise.all([
			refreshChatList(localStorage.token, { refreshPinned: true }),
			initFolders()
		]);
		if (result.accepted) {
			await Promise.all(Object.values(folderRegistry).map((folder) => folder?.setFolderItems?.()));
			chatListReady = true;
		}
	};

	const loadMoreChats = async () => {
		if (chatListLoading || allChatsLoaded || !$showSidebar) {
			return;
		}

		chatListLoading = true;

		await loadNextChatListPage(localStorage.token);

		chatListLoading = false;
	};

	const applyFolderUnreadCounts = (folderUnreadCounts: Record<string, number>) => {
		folders = Object.fromEntries(
			Object.entries(folders).map(([id, folder]) => [
				id,
				id in folderUnreadCounts ? { ...folder, unread_count: folderUnreadCounts[id] } : folder
			])
		);
		_folders.update((folderList) =>
			folderList.map((folder) =>
				folder.id in folderUnreadCounts
					? { ...folder, unread_count: folderUnreadCounts[folder.id] }
					: folder
			)
		);
	};

	const applyChatReadState = (data) => {
		if (data?.folder_unread_counts) {
			applyFolderUnreadCounts(data.folder_unread_counts);
		}

		if (data?.chat_id && typeof data?.last_read_at === 'number') {
			setChatReadAt(data.chat_id, data.last_read_at);
			for (const folder of Object.values(folderRegistry)) {
				folder?.setChatReadAt?.(data.chat_id, data.last_read_at);
			}
		}
	};

	const markAllChatsReadHandler = async () => {
		const res = await markChatsRead(localStorage.token).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!res) return;

		showChatsMenu = false;
		if (res.folder_unread_counts) {
			applyFolderUnreadCounts(res.folder_unread_counts);
		}
		setAllChatsRead();
		for (const folder of Object.values(folderRegistry)) {
			folder?.setAllChatsRead?.();
		}
	};

	const importChatHandler = async (items, pinned = false, folderId = null) => {
		if (!canImportChats) {
			toast.error($i18n.t('Access prohibited'));
			return;
		}

		console.log('importChatHandler', items, pinned, folderId);
		for (const item of items) {
			console.log(item);
			if (item.chat) {
				await importChats(localStorage.token, [
					{
						chat: item.chat,
						meta: item?.meta ?? {},
						pinned: pinned,
						folder_id: folderId,
						created_at: item?.created_at ?? null,
						updated_at: item?.updated_at ?? null
					}
				]);
			}
		}

		initChatList();
	};

	const inputFilesHandler = async (files) => {
		console.log(files);

		for (const file of files) {
			const reader = new FileReader();
			reader.onload = async (e) => {
				const content = e.target.result;

				try {
					let chatItems = JSON.parse(content);
					if (chatItems?.chat) chatItems = [chatItems];
					if (!Array.isArray(chatItems)) throw new Error('Expected a chat or a list of chats');
					importChatHandler(chatItems);
				} catch {
					toast.error($i18n.t(`Invalid file format.`));
				}
			};

			reader.readAsText(file);
		}
	};

	const tagEventHandler = async (type, tagName, chatId) => {
		console.log(type, tagName, chatId);
		if (type === 'delete') {
			initChatList();
		} else if (type === 'add') {
			initChatList();
		}
	};

	let draggedOver = false;

	const onDragOver = (e) => {
		e.preventDefault();

		// Check if a file is being draggedOver.
		if (e.dataTransfer?.types?.includes('Files')) {
			draggedOver = true;
		} else {
			draggedOver = false;
		}
	};

	const onDragLeave = () => {
		draggedOver = false;
	};

	const onDrop = async (e) => {
		e.preventDefault();
		console.log(e); // Log the drop event

		// Perform file drop check and handle it accordingly
		if (e.dataTransfer?.files) {
			const inputFiles = Array.from(e.dataTransfer?.files);

			if (inputFiles && inputFiles.length > 0) {
				console.log(inputFiles); // Log the dropped files
				inputFilesHandler(inputFiles); // Handle the dropped files
			}
		}

		draggedOver = false; // Reset draggedOver status after drop
	};

	const onKeyDown = (e) => {
		if (
			e.key === 'Escape' &&
			!e.isComposing &&
			e.keyCode !== 229 &&
			!inboxOpened &&
			$selectedChatIds.size > 0 &&
			!showDeleteSelectedConfirm
		) {
			e.preventDefault();
			chatSelection.clear();
		}
		if (e.key === 'Shift') {
			shiftKey = true;
		}
	};

	const onKeyUp = (e) => {
		if (e.key === 'Shift') {
			shiftKey = false;
		}
	};

	const onFocus = () => {};

	const onBlur = () => {
		shiftKey = false;
		selectedChatId = null;
	};

	const closeMobileSidebar = () => {
		if ($mobile) {
			showSidebar.set(false);
		}
	};

	const MIN_WIDTH = 220;
	const MAX_WIDTH = 480;
	let viewportWidth = 320;
	$: mobileWidth = Math.min(380, Math.max(0, viewportWidth - 40));

	let isResizing = false;
	let activePointerId: number | null = null;
	let activeResizer: HTMLElement | null = null;

	let startWidth = 0;
	let startClientX = 0;

	const resizeStartHandler = (e: PointerEvent) => {
		if ($mobile) return;

		e.preventDefault();
		isResizing = true;
		activePointerId = e.pointerId;
		activeResizer = e.currentTarget as HTMLElement;
		activeResizer.setPointerCapture?.(e.pointerId);

		startClientX = e.clientX;
		startWidth = $sidebarWidth ?? 245;

		document.body.style.userSelect = 'none';
	};

	const resizeEndHandler = (e?: PointerEvent) => {
		if (!isResizing) return;
		if (e && activePointerId !== null && e.pointerId !== activePointerId) return;

		isResizing = false;

		if (activePointerId !== null && activeResizer?.hasPointerCapture?.(activePointerId)) {
			activeResizer.releasePointerCapture(activePointerId);
		}
		activePointerId = null;
		activeResizer = null;

		document.body.style.userSelect = '';
		localStorage.setItem('sidebarWidth', String($sidebarWidth));
	};

	const resizeSidebarHandler = (endClientX: number) => {
		// In RTL the sidebar sits on the right, so dragging left widens it.
		const dx = (endClientX - startClientX) * (document.documentElement.dir === 'rtl' ? -1 : 1);
		const newSidebarWidth = Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, startWidth + dx));

		sidebarWidth.set(newSidebarWidth);
		document.documentElement.style.setProperty('--sidebar-width', `${newSidebarWidth}px`);
	};

	const resizeKeyHandler = (e: KeyboardEvent) => {
		if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;

		e.preventDefault();
		const delta =
			(e.key === 'ArrowLeft' ? -10 : 10) * (document.documentElement.dir === 'rtl' ? -1 : 1);
		sidebarWidth.set(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, ($sidebarWidth ?? 245) + delta)));
		localStorage.setItem('sidebarWidth', String($sidebarWidth));
	};

	onDestroy(() => {
		if (isResizing) {
			document.body.style.userSelect = '';
		}
	});

	onMount(() =>
		onSocketRestored(() => {
			initChannels();
			initTeams();
			refreshChatRows();
		})
	);

	onMount(async () => {
		try {
			const width = Number(localStorage.getItem('sidebarWidth'));
			if (!Number.isNaN(width) && width >= MIN_WIDTH && width <= MAX_WIDTH) {
				sidebarWidth.set(width);
			}
		} catch {}

		document.documentElement.style.setProperty('--sidebar-width', `${$sidebarWidth}px`);
		sidebarWidth.subscribe((w) => {
			document.documentElement.style.setProperty('--sidebar-width', `${w}px`);
		});

		showSidebar.set(!$mobile ? localStorage.sidebar === 'true' : false);

		const unsubscribers = [
			mobile.subscribe((value) => {
				if ($showSidebar && value) {
					showSidebar.set(false);
				}

				if ($showSidebar && !value) {
					const navElement = document.getElementsByTagName('nav')[0];
					if (navElement) {
						navElement.style['-webkit-app-region'] = 'drag';
					}
				}
			}),
			showSidebar.subscribe(async (value) => {
				localStorage.sidebar = value;
				if ($mobile && value && $showTabs) showTabs.set(false);

				// nav element is not available on the first render
				const navElement = document.getElementsByTagName('nav')[0];

				if (navElement) {
					if ($mobile) {
						if (!value) {
							navElement.style['-webkit-app-region'] = 'drag';
						} else {
							navElement.style['-webkit-app-region'] = 'no-drag';
						}
					} else {
						navElement.style['-webkit-app-region'] = 'drag';
					}
				}
			})
		];

		window.addEventListener('keydown', onKeyDown);
		window.addEventListener('keyup', onKeyUp);

		window.addEventListener('focus', onFocus);
		window.addEventListener('blur', onBlur);

		const dropZone = document.getElementById('sidebar');
		if (dropZone) {
			dropZone.addEventListener('dragover', onDragOver);
			dropZone.addEventListener('drop', onDrop);
			dropZone.addEventListener('dragleave', onDragLeave);
		}

		const socketInstance = $socket;
		socketInstance?.on('events', chatActiveEventHandler);

		const unregisterFolderRefreshHandler = registerFolderRefreshHandler(async (folderId, chat) => {
			// null refreshes the folder tree; undefined refreshes all folder chat lists.
			if (folderId === null) {
				return initFolders();
			}

			if (folderId) {
				return folderRegistry[folderId]?.setFolderItems?.();
			}

			return Promise.all(Object.values(folderRegistry).map((folder) => folder?.setFolderItems?.()));
		});

		await tick();
		await initSidebarData();
		initPinnedMenuSortable();

		return () => {
			unsubscribers.forEach((unsubscriber) => unsubscriber());

			window.removeEventListener('keydown', onKeyDown);
			window.removeEventListener('keyup', onKeyUp);

			window.removeEventListener('focus', onFocus);
			window.removeEventListener('blur', onBlur);

			if (dropZone) {
				dropZone.removeEventListener('dragover', onDragOver);
				dropZone.removeEventListener('drop', onDrop);
				dropZone.removeEventListener('dragleave', onDragLeave);
			}

			socketInstance?.off('events', chatActiveEventHandler);

			unregisterFolderRefreshHandler();
		};
	});

	// Handler for chat events (defined outside onMount for proper cleanup)
	const chatActiveEventHandler = async (event: {
		chat_id: string;
		message_id: string;
		data: {
			type: string;
			data: {
				active?: boolean;
				pending_approval?: boolean;
				folder_id?: string | null;
				last_read_at?: number;
				folder_unread_counts?: Record<string, number>;
			};
		};
	}) => {
		if (event.data?.type === 'chat:active') {
			updateFolderChatLists({
				id: event.chat_id,
				active: event.data.data?.active ?? false,
				pending_approval: event.data.data?.pending_approval ?? false
			});
			const eventData = event.data.data ?? {};
			if (eventData.folder_unread_counts) {
				applyFolderUnreadCounts(eventData.folder_unread_counts);
			}
			const active = eventData.active ?? false;
			const pendingApproval = eventData.pending_approval ?? false;
			const found = setChatActive(event.chat_id, active, pendingApproval);
			let foundInFolder = false;
			for (const folder of Object.values(folderRegistry)) {
				foundInFolder =
					folder?.setChatActive?.(event.chat_id, active, pendingApproval) || foundInFolder;
			}
			if (!foundInFolder && active && eventData.folder_id) {
				await folderRegistry[eventData.folder_id]?.setFolderItems?.();
			}
			if (!found && active) {
				await refreshChatRows();
			}
		} else if (event.data?.type === 'chat:list') {
			if (typeof event.data.data?.last_read_at === 'number')
				updateFolderChatLists({ id: event.chat_id, last_read_at: event.data.data.last_read_at });
			const eventData = event.data.data ?? {};
			const folderUnreadCounts = eventData.folder_unread_counts;
			if (folderUnreadCounts) {
				applyFolderUnreadCounts(folderUnreadCounts);
			}

			if (typeof eventData.last_read_at === 'number') {
				setChatReadAt(event.chat_id, eventData.last_read_at);
				for (const folder of Object.values(folderRegistry)) {
					folder?.setChatReadAt?.(event.chat_id, eventData.last_read_at);
				}
				return;
			}

			await refreshChatRows();
			if (eventData.folder_id) {
				await folderRegistry[eventData.folder_id]?.setFolderItems?.();
			}
		}
	};

	const openSidebarPage = (href: string, label = '') => {
		const url = new URL(href, location.origin);
		if (!appLayout?.openPageTab || url.origin !== location.origin || !pageTabKey(url)) return false;
		appLayout.openPageTab({ href: url.pathname + url.search + url.hash, label });
		closeMobileSidebar();
		return true;
	};
	const sidebarLinkClickHandler = (event: MouseEvent) => {
		if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
			return;
		const link = (event.target as Element)?.closest<HTMLAnchorElement>('#sidebar a[href]');
		if (!link || link.target === '_blank' || link.hasAttribute('download')) return;
		if (link.closest('#sidebar-chat-item')?.querySelector('[role="checkbox"]')) return;
		if (link.pathname.startsWith('/c/') && link.pathname !== `/c/${$chatId}`) return;
		if (link.pathname === '/' && !link.search) return;
		if (openSidebarPage(link.href, link.getAttribute('aria-label') || link.textContent?.trim())) {
			event.preventDefault();
			event.stopImmediatePropagation();
		}
	};

	const sidebarPageDragHandler = (event: DragEvent) => {
		if (!(event.target instanceof Element) || !event.dataTransfer) return;
		const link =
			event.target.closest<HTMLAnchorElement>('#sidebar a[href]') ??
			(event.target.closest('#sidebar')
				? event.target.querySelector<HTMLAnchorElement>('a[href]')
				: null);
		if (!link) return;
		const url = new URL(link.href);
		if (
			url.origin !== location.origin ||
			!pageTabKey(url) ||
			url.pathname.startsWith('/c/') ||
			(url.pathname === '/' && !url.search)
		)
			return;
		const item = {
			type: 'page',
			href: url.pathname + url.search + url.hash,
			label: link.getAttribute('aria-label') || link.textContent?.trim() || ''
		};
		event.dataTransfer.setData('application/x-open-webui-page', JSON.stringify(item));
		event.dataTransfer.setData('application/x-open-webui-drag', '');
		event.dataTransfer.setData('text/plain', JSON.stringify(item));
		event.dataTransfer.effectAllowed = 'copyMove';
	};

	const newChatHandler = async (event?: MouseEvent) => {
		if (event && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) return;
		event?.preventDefault();
		selectedChatId = null;
		selectedFolder.set(null);
		closeMobileSidebar();

		if (appLayout?.initNewChat && !$page.url.pathname.startsWith('/teams/'))
			await appLayout.initNewChat({ preserveTabs: true });
		else await goto('/');
	};

	const itemClickHandler = async () => {
		selectedChatId = null;
		chatId.set('');

		closeMobileSidebar();

		await tick();
	};

	const isWindows = /Windows/i.test(navigator.userAgent);
</script>

<!-- Which sections show; in every section's ⋯ menu and the user menu, the way back once all are hidden. -->
{#snippet sectionChecklist()}
	<DropdownSub
		contentClass="select-none z-50 max-h-80 overflow-y-auto"
		maxWidth={320}
		sideOffset={6}
	>
		<button
			slot="trigger"
			type="button"
			class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
		>
			<Sidebar className="size-3.5" />
			<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Sidebar')}</span>
			<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
		</button>
		{#each availableSections as section (section)}
			{@const shown = !hiddenSections.includes(section)}
			<button
				type="button"
				role="menuitemcheckbox"
				aria-checked={shown}
				on:click={() => toggleSection(section)}
			>
				<span class="flex-1 text-start">{sectionLabels[section]}</span>
				{#if shown}<CheckIcon className="size-3! shrink-0" />{/if}
			</button>
		{/each}
	</DropdownSub>
{/snippet}

<!-- Every section heading's ⋯ menu ends with these. -->
{#snippet sectionVisibilityItems(id: string, close = () => {})}
	<button
		class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
		on:click={() => {
			close();
			toggleSection(id);
		}}
	>
		<EyeSlashIcon className="size-3.5" />
		<div class="flex items-center">{$i18n.t('Hide from sidebar')}</div>
	</button>
	{@render sectionChecklist()}
{/snippet}

<!-- A ⋯ menu for headings that have no other menu items. -->
{#snippet sectionMoreMenu(id: string)}
	<Dropdown align="start">
		<Tooltip content={$i18n.t('More')}>
			<button
				type="button"
				class="flex items-center justify-center w-7 h-7 rounded-lg text-base-300 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400 transition-colors duration-100"
				aria-label={$i18n.t('More')}
			>
				<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
			</button>
		</Tooltip>

		<div slot="content">
			<DropdownMenu className="min-w-[10.625rem]">
				{@render sectionVisibilityItems(id)}
			</DropdownMenu>
		</div>
	</Dropdown>
{/snippet}

<ConfirmDialog
	bind:show={showDeleteSelectedConfirm}
	title={$i18n.t('Delete {{count}} chats?', { count: deleteSelectedIds.length })}
	confirmLabel={$i18n.t('Delete')}
	on:confirm={() => applySelectedChatAction('delete', deleteSelectedIds)}
/>

<ChannelModal
	bind:show={showCreateChannel}
	onSubmit={async (payload: any) => {
		let { type, name, is_private, access_grants, group_ids, user_ids } = payload ?? {};
		name = name?.trim();

		if (type === 'dm') {
			if (!user_ids || user_ids.length === 0) {
				toast.error($i18n.t('Please select at least one user for Direct Message channel.'));
				return;
			}
		} else {
			if (!name) {
				toast.error($i18n.t('Channel name cannot be empty.'));
				return;
			}
		}

		const res = await createNewChannel(localStorage.token, {
			type: type,
			name: name,
			is_private: is_private,
			access_grants: access_grants,
			group_ids: group_ids,
			user_ids: user_ids
		}).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			$socket.emit('join-channels', { auth: { token: $user?.token } });
			await initChannels();
			showCreateChannel = false;
			showChannels = true;
			if (!openSidebarPage(`/channels/${res.id}`, res.name)) goto(`/channels/${res.id}`);
		}
	}}
/>

<TeamModal
	bind:show={showCreateTeam}
	onSaved={async (team) => {
		await initTeams();
		showTeams = true;
		goto(`/teams/${team.id}`);
	}}
/>

{#if $config?.features?.enable_folders && ($user?.role === 'admin' || ($user?.permissions?.features?.folders ?? true))}
	<FolderModal bind:show={showCreateFolderModal} onSubmit={createFolder} />

	{#if showOpenDirectory}
		<OpenDirectoryModal
			bind:show={showOpenDirectory}
			machines={directoryMachines}
			onSelect={openDirectory}
		/>
	{/if}
{/if}

<svelte:document on:click|capture={sidebarLinkClickHandler} />

<svelte:window
	on:dragstart|capture={sidebarPageDragHandler}
	bind:innerWidth={viewportWidth}
	on:pointermove={(e) => {
		if (!isResizing) return;
		if (activePointerId !== null && e.pointerId !== activePointerId) return;
		resizeSidebarHandler(e.clientX);
	}}
	on:pointerup={resizeEndHandler}
	on:pointercancel={resizeEndHandler}
/>

{#if $config?.features?.enable_notifications}
	{#key $user?.id}<InboxHost bind:this={inboxHost} panel={inboxPanel} />{/key}
{/if}

<MobileSwipePanel
	open={$showSidebar}
	enabled={$mobile}
	blocked={!!$showTabs}
	width={$mobile ? mobileWidth : $sidebarWidth}
	onOpenChange={(open) => showSidebar.set(open)}
	let:visible
	let:progress
	let:panelStyle
	let:backdropStyle
>
	<!-- svelte-ignore a11y-no-static-element-interactions -->

	{#if visible}
		<div
			class="fixed md:hidden z-40 top-0 end-0 start-0 bottom-0 bg-base-1000 w-full min-h-screen h-screen flex justify-center overflow-hidden overscroll-contain {progress >
			0.02
				? ''
				: 'pointer-events-none'}"
			style={backdropStyle}
			on:mousedown={() => {
				showSidebar.set(false);
			}}
		></div>
	{/if}

	<SearchModal
		bind:show={$showSearch}
		onClose={() => {
			if ($mobile) {
				showSidebar.set(false);
			}
		}}
	/>

	<button
		id="sidebar-new-chat-button"
		class="hidden"
		on:click={() => {
			newChatHandler();
		}}
	/>

	{#if !$mobile && !$showSidebar}
		<div
			class="w-[calc(42px*var(--app-text-scale,1))] shrink-0 pt-0.5 pb-1 px-1 flex flex-col justify-between text-base-700 dark:text-base-300 hover:bg-base-50/30 dark:hover:bg-base-800/30 h-full z-10 transition-all border-e-[0.5px] border-base-50 dark:border-base-850/30"
			id="sidebar"
			role="navigation"
			aria-label={$i18n.t(inboxOpened ? 'Notifications' : 'Chat history')}
		>
			<div
				class="flex flex-col flex-1 {isWindows ? 'cursor-pointer' : 'cursor-[e-resize]'}"
				role="presentation"
				on:click={async () => {
					showSidebar.set(!$showSidebar);
					await tick();
					closeSidebarButton?.focus();
				}}
			>
				<div class="pb-0.5">
					<Tooltip
						content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
						placement="right"
					>
						<button
							bind:this={openSidebarButton}
							id="sidebar-open-button"
							class="flex size-8.5 shrink-0 items-center justify-center transition group {isWindows
								? 'cursor-pointer'
								: 'cursor-[e-resize]'}"
							aria-label={`${$i18n.t('Open Sidebar')}${$config?.features?.enable_notifications && $inboxCount ? ` · ${$i18n.t('Notifications')} (${$inboxCount})` : ''}`}
						>
							<div
								class="self-center relative flex size-[calc(30px*var(--app-text-scale,1))] items-center justify-center rounded-xl transition group-hover:bg-base-100 dark:group-hover:bg-base-900"
							>
								<!-- LICENSE covers this Open WebUI sidebar logo.
							Do not alter, remove, obscure, or replace it except as LICENSE permits:
							https://docs.openwebui.com/license. -->
								<img
									src="{WEBUI_BASE_URL}/static/favicon.png"
									class="sidebar-new-chat-icon size-5 rounded-full group-hover:hidden"
									alt=""
								/>

								<Sidebar className="size-4 hidden group-hover:flex" />
								<InboxBadge className="-top-0.5 -translate-x-0.5 text-[0.5625rem]" />
							</div>
						</button>
					</Tooltip>
				</div>

				<div class="-gap-0.5">
					{#each pinnedItems as itemId (itemId)}
						{@const meta = getMenuItemMeta(itemId)}
						{#if itemId === 'newChat'}
							<div class="">
								<Tooltip content={$i18n.t('New Chat')} placement="right">
									<a
										class=" cursor-pointer flex h-7.5 w-8 items-center justify-center transition group"
										href="/"
										draggable="false"
										on:click={async (e) => {
											e.stopImmediatePropagation();
											e.preventDefault();

											newChatHandler();
										}}
										aria-label={$i18n.t('New Chat')}
									>
										<div
											class="self-center flex size-[calc(30px*var(--app-text-scale,1))] items-center justify-center rounded-xl transition group-hover:bg-base-100 dark:group-hover:bg-base-900"
										>
											<EditPencilIcon className="size-3.75" strokeWidth="1.5" />
										</div>
									</a>
								</Tooltip>
							</div>
						{:else if itemId === 'search'}
							<div>
								<Tooltip content={$i18n.t('Search')} placement="right">
									<button
										class=" cursor-pointer flex h-7.5 w-8 items-center justify-center transition group"
										on:click={(e) => {
											e.stopImmediatePropagation();
											e.preventDefault();

											showSearch.set(true);
										}}
										draggable="false"
										aria-label={$i18n.t('Search')}
									>
										<div
											class="self-center flex size-[calc(30px*var(--app-text-scale,1))] items-center justify-center rounded-xl transition group-hover:bg-base-100 dark:group-hover:bg-base-900"
										>
											<SearchIcon className="size-3.75" strokeWidth="1.5" />
										</div>
									</button>
								</Tooltip>
							</div>
						{:else if meta && isMenuItemVisible(itemId)}
							<div class="">
								<Tooltip content={$i18n.t(meta.label)} placement="right">
									<a
										class=" cursor-pointer flex h-7.5 w-8 items-center justify-center transition group"
										href={meta.href}
										on:click={async (e) => {
											e.stopImmediatePropagation();
											e.preventDefault();
											goto(meta.href);
											itemClickHandler();
										}}
										draggable="true"
										aria-label={$i18n.t(meta.label)}
									>
										<div
											class="self-center flex size-[calc(30px*var(--app-text-scale,1))] items-center justify-center rounded-xl transition group-hover:bg-base-100 dark:group-hover:bg-base-900"
										>
											{#if itemId === 'library'}
												<NotesIcon className="size-3.75" strokeWidth="1.5" />
											{:else if itemId === 'workspace'}
												<WorkspaceIcon className="size-3.75" strokeWidth="1.5" />
											{:else if itemId === 'automations'}
												<ClockIcon className="size-3.75" strokeWidth="1.5" />
											{:else if itemId === 'calendar'}
												<CalendarIcon className="size-3.75" strokeWidth="1.5" />
											{:else if itemId === 'tasks'}
												<TaskListIcon className="size-3.75" />
											{:else if itemId === 'playground'}
												<CodeIcon className="size-3.75" strokeWidth="1.5" />
											{/if}
										</div>
									</a>
								</Tooltip>
							</div>
						{/if}
					{/each}
				</div>
			</div>

			<div>
				<div>
					<div class=" flex justify-center items-center">
						{#if $user !== undefined && $user !== null}
							<UserMenu role={$user?.role} profile={$config?.features?.enable_user_status ?? true}>
								<svelte:fragment slot="sidebar">{@render sectionChecklist()}</svelte:fragment>
								<button
									type="button"
									class=" cursor-pointer flex size-8.5 items-center justify-center transition group"
									aria-label={$i18n.t('User menu')}
								>
									<div
										class="self-center relative flex size-[calc(30px*var(--app-text-scale,1))] items-center justify-center rounded-xl transition group-hover:bg-base-100 dark:group-hover:bg-base-900"
									>
										<img
											src={`${WEBUI_API_BASE_URL}/users/${$user?.id}/profile/image`}
											class="size-5.5 object-cover rounded-full"
											alt={$i18n.t('Open User Profile Menu')}
											aria-label={$i18n.t('Open User Profile Menu')}
										/>

										{#if $config?.features?.enable_user_status}
											<div class="absolute -bottom-0.5 -end-0.5">
												<span class="relative flex size-2.5">
													<span
														class="relative inline-flex size-2.5 rounded-full {true
															? 'bg-green-500'
															: 'bg-base-300 dark:bg-base-700'} border-2 border-base-0 dark:border-base-900"
													></span>
												</span>
											</div>
										{/if}
									</div>
								</button>
							</UserMenu>
						{/if}
					</div>
				</div>
			</div>
		</div>
	{/if}

	<!-- {$i18n.t('New Folder')} -->
	<!-- {$i18n.t('Pinned')} -->

	{#if visible || !$mobile}
		<div
			bind:this={navElement}
			id={visible ? 'sidebar' : undefined}
			role="navigation"
			aria-label={$i18n.t('Chat history')}
			aria-hidden={!$showSidebar}
			inert={!$showSidebar}
			class="h-screen max-h-[100dvh] min-h-screen select-none {$mobile
				? visible
					? 'bg-base-50 dark:bg-base-950 z-50'
					: 'bg-transparent z-0 pointer-events-none'
				: `bg-base-50 dark:bg-base-950 z-50 ${$showSidebar ? '' : 'pointer-events-none'}`} shrink-0 text-base-700 dark:text-base-300 text-[0.8125rem] leading-5 fixed top-0 start-0 overflow-x-hidden
        "
			style={$mobile
				? `${panelStyle} --sidebar-width: ${mobileWidth}px;`
				: `width: ${$showSidebar ? 'var(--sidebar-width)' : '0'}; transition: width 250ms cubic-bezier(0.22, 1, 0.36, 1);`}
			data-state={$showSidebar}
		>
			<div
				class=" my-auto flex flex-col justify-between h-screen max-h-[100dvh] w-[var(--sidebar-width)] overflow-x-hidden scrollbar-hidden z-50 border-e border-base-50 dark:border-base-850/30"
			>
				<div
					class="sidebar {$mobile
						? 'px-0.75 pt-1 pb-1 -mb-2'
						: 'px-1 pt-0.5 pb-0.5'} flex shrink-0 justify-between space-x-1 text-base-600 dark:text-base-400 sticky top-0 z-10"
				>
					<a
						class="flex items-center rounded-xl size-8.5 {$mobile
							? 'h-full'
							: 'shrink-0'} justify-center hover:bg-base-100 dark:hover:bg-base-900 transition no-drag-region"
						href="/"
						draggable="false"
						aria-label={$i18n.t('New Chat')}
						on:click={newChatHandler}
					>
						<!-- LICENSE covers this Open WebUI sidebar logo.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
						<img
							crossorigin="anonymous"
							src="{WEBUI_BASE_URL}/static/favicon.png"
							class="sidebar-new-chat-icon size-5 rounded-full"
							alt=""
						/>
					</a>

					<a href="/" class="flex min-w-0 flex-1 px-0.5" on:click={newChatHandler}>
						<!-- LICENSE covers this Open WebUI sidebar name.
					Do not alter, remove, obscure, or replace it except as LICENSE permits:
					https://docs.openwebui.com/license. -->
						<div
							id="sidebar-webui-name"
							class=" self-center truncate font-normal text-base-700 dark:text-base-200"
						>
							{$WEBUI_NAME}
						</div>
					</a>
					<div class="flex shrink-0 items-center gap-px">
						{#if $config?.features?.enable_notifications}<InboxButton
								onClose={() => inboxHost.close()}
							/>{/if}
						<Tooltip
							content={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							placement="bottom"
						>
							<button
								bind:this={closeSidebarButton}
								class="flex size-[1.875rem] justify-center items-center rounded-lg hover:bg-base-100 dark:hover:bg-base-900 transition {isWindows
									? 'cursor-pointer'
									: 'cursor-[w-resize]'}"
								on:click={async () => {
									showSidebar.set(!$showSidebar);
									await tick();
									openSidebarButton?.focus();
								}}
								aria-label={$showSidebar ? $i18n.t('Close Sidebar') : $i18n.t('Open Sidebar')}
							>
								<div class=" self-center">
									<Sidebar className="size-4" />
								</div>
							</button>
						</Tooltip>
					</div>

					<div
						class="{!inboxOpened && scrollTop > 0
							? 'visible'
							: 'invisible'} sidebar-bg-gradient-to-b bg-linear-to-b from-base-50 dark:from-base-950 to-transparent from-50% pointer-events-none absolute inset-0 -z-10 -mb-6"
					></div>
				</div>

				{#if $config?.features?.enable_notifications}
					{#key $user?.id}
						<InboxPanel
							bind:this={inboxPanel}
							active={inboxOpened}
							onClose={() => void inboxHost.close()}
							onSelect={(item) => inboxHost.select(item)}
						/>
					{/key}
				{/if}

				<div
					class="relative flex flex-col flex-1 overflow-y-auto scrollbar-hidden space-y-1.5 {$mobile
						? 'pt-1.5'
						: ''} pb-2.5"
					style:display={inboxOpened ? 'none' : undefined}
					on:scroll={(e) => {
						if (e.target.scrollTop === 0) {
							scrollTop = 0;
						} else {
							scrollTop = e.target.scrollTop;
						}
					}}
				>
					<div class="pb-1">
						<div id="pinned-menu-items-list">
							{#each pinnedItems as itemId (itemId)}
								{@const meta = getMenuItemMeta(itemId)}
								{#if itemId === 'newChat'}
									<div
										class="@container px-1 flex justify-center text-base-700 dark:text-base-300"
										data-id={itemId}
									>
										<a
											id="sidebar-new-chat-button"
											class="group grow flex items-center space-x-2 rounded-xl h-7.5 px-2 hover:bg-base-100 dark:hover:bg-base-900 transition outline-none"
											href="/"
											draggable="false"
											on:click={newChatHandler}
											aria-label={$i18n.t('New Chat')}
										>
											<div class="self-center flex size-4 shrink-0 items-center justify-center">
												<EditPencilIcon className="size-3.75" strokeWidth="1.5" />
											</div>

											<div class="flex flex-1 self-center translate-y-[0.5px]">
												<div class=" self-center text-[0.8125rem] leading-5">
													{$i18n.t('New Chat')}
												</div>
											</div>

											<HotkeyHint name="newChat" className=" hover-reveal @max-[11.5rem]:hidden " />
										</a>
									</div>
								{:else if itemId === 'search'}
									<div
										class="@container px-1 flex justify-center text-base-700 dark:text-base-300"
										data-id={itemId}
									>
										<button
											id="sidebar-search-button"
											class="group grow flex items-center space-x-2 rounded-xl h-7.5 px-2 hover:bg-base-100 dark:hover:bg-base-900 transition outline-none"
											on:click={() => {
												showSearch.set(true);
											}}
											draggable="false"
											aria-label={$i18n.t('Search')}
										>
											<div class="self-center flex size-4 shrink-0 items-center justify-center">
												<SearchIcon strokeWidth="1.5" className="size-3.75" />
											</div>

											<div class="flex flex-1 self-center translate-y-[0.5px]">
												<div class=" self-center text-[0.8125rem] leading-5">
													{$i18n.t('Search')}
												</div>
											</div>
											<HotkeyHint name="search" className=" hover-reveal @max-[8.5rem]:hidden " />
										</button>
									</div>
								{:else if meta && isMenuItemVisible(itemId)}
									<div
										class="px-1 flex justify-center text-base-700 dark:text-base-300"
										data-id={itemId}
									>
										<a
											id="sidebar-{itemId}-button"
											class="grow flex items-center space-x-2 rounded-xl h-7.5 px-2 transition hover:bg-base-100 dark:hover:bg-base-900"
											href={meta.href}
											on:click={itemClickHandler}
											draggable="true"
											aria-label={$i18n.t(meta.label)}
										>
											<div class="self-center flex size-4 shrink-0 items-center justify-center">
												{#if itemId === 'library'}
													<NotesIcon className="size-3.75" strokeWidth="1.5" />
												{:else if itemId === 'workspace'}
													<WorkspaceIcon className="size-3.75" strokeWidth="1.5" />
												{:else if itemId === 'automations'}
													<ClockIcon className="size-3.75" strokeWidth="1.5" />
												{:else if itemId === 'calendar'}
													<CalendarIcon className="size-3.75" strokeWidth="1.5" />
												{:else if itemId === 'tasks'}
													<TaskListIcon className="size-3.75" />
												{:else if itemId === 'playground'}
													<CodeIcon className="size-3.75" strokeWidth="1.5" />
												{/if}
											</div>

											<div class="flex self-center translate-y-[0.5px]">
												<div class=" self-center text-[0.8125rem] leading-5">
													{$i18n.t(meta.label)}
												</div>
											</div>
										</a>
									</div>
								{/if}
							{/each}
						</div>
					</div>

					<div class="flex flex-col space-y-1.5" use:sortableSections>
						{#each visibleSections as sectionId (sectionId)}
							<div data-section-id={sectionId}>
								{#if sectionId === 'models'}
									<SidebarSection
										id="sidebar-models"
										bind:open={showPinnedModels}
										name={$i18n.t('Models')}
										dragAndDrop={false}
									>
										<svelte:fragment slot="action">
											{@render sectionMoreMenu('models')}
										</svelte:fragment>
										<PinnedModelList bind:selectedChatId {shiftKey} />
									</SidebarSection>
								{:else if sectionId === 'notes'}
									<SidebarSection
										id="sidebar-pinned-notes"
										bind:open={showPinnedNotes}
										name={$i18n.t('Notes')}
										dragAndDrop={false}
										onAdd={async () => {
											const note = await createNoteHandler('New Note');
											if (note) {
												if (!openSidebarPage(`/notes/${note.id}`, note.title))
													goto(`/notes/${note.id}`);
											}
										}}
										onAddLabel={$i18n.t('New Note')}
									>
										<svelte:fragment slot="action">
											{@render sectionMoreMenu('notes')}
										</svelte:fragment>
										<PinnedNoteList bind:selectedChatId />
									</SidebarSection>
								{:else if sectionId === 'channels'}
									<SidebarSection
										id="sidebar-channels"
										bind:open={showChannels}
										name={$i18n.t('Channels')}
										dragAndDrop={false}
										onAdd={$user?.role === 'admin' ||
										($user?.permissions?.features?.channels ?? true)
											? async () => {
													await tick();

													setTimeout(() => {
														showCreateChannel = true;
													}, 0);
												}
											: null}
										onAddLabel={$i18n.t('Create Channel')}
									>
										<svelte:fragment slot="action">
											{@render sectionMoreMenu('channels')}
										</svelte:fragment>
										{#each channelGroups as group, groupIdx}
											{#if groupIdx > 0}
												<hr class=" border-base-100/40 dark:border-base-800/10 my-1.5 w-full" />
											{/if}
											{#each group as channel (channel.id)}
												<ChannelItem
													{channel}
													onUpdate={async () => {
														await initChannels();
													}}
												/>
											{/each}
										{/each}
									</SidebarSection>
								{:else if sectionId === 'teams'}
									<SidebarSection
										id="sidebar-teams"
										bind:open={showTeams}
										name={$i18n.t('Teams')}
										on:drop={(e) => {
											// A sub-team dropped on the section heading moves to the top level.
											const { type, id } = e.detail;
											if (type === 'team' && $teams.find((team) => team.id === id)?.parent_id) {
												moveTeam(id, null);
											}
										}}
									>
										<!-- One +: search the teams to join, or create one. -->
										<svelte:fragment slot="action">
											{@render sectionMoreMenu('teams')}
											{#if canCreateTeams || browsableTeams.length > 0}
												<AddTeamMenu
													teams={browsableTeams}
													onCreate={canCreateTeams ? () => (showCreateTeam = true) : null}
													onOpen={(team) => goto(`/teams/${team.id}`)}
													onJoined={async () => {
														await initTeams();
														showTeams = true;
													}}
												/>
											{/if}
										</svelte:fragment>
										{#each activeTeams.filter((team) => !activeTeams.some((parent) => parent.id === team.parent_id)) as team (team.id)}
											<TeamItem {team} onMove={moveTeam} />
										{/each}
										{#if archivedTeams.length > 0}
											<button
												type="button"
												class="flex w-full items-center gap-1 rounded-xl px-2 py-1 text-xs text-base-400 transition hover:text-base-600 dark:text-base-500 dark:hover:text-base-300"
												aria-expanded={showArchivedTeams}
												on:click={() => (showArchivedTeams = !showArchivedTeams)}
											>
												{$i18n.t('Archived')}
												<span>{archivedTeams.length}</span>
											</button>
											{#if showArchivedTeams}
												<div class="opacity-60">
													{#each archivedTeams as team (team.id)}
														<TeamItem {team} onMove={moveTeam} />
													{/each}
												</div>
											{/if}
										{/if}
									</SidebarSection>
								{:else if sectionId === 'folders'}
									<SidebarSection
										id="sidebar-folders"
										bind:open={showFolders}
										name={$i18n.t('Folders')}
										on:change={(e) => {
											if (!e.detail) renamingSectionId = null;
										}}
										onAdd={directoryMachines.length
											? null
											: () => {
													showCreateFolderModal = true;
												}}
										onAddLabel={$i18n.t('New Folder')}
										on:drop={async (e) => {
											const { type, id, item } = e.detail;

											if (type === 'folder') {
												// Dropped on the section itself: top level, outside any section of yours.
												// While grouped, sections are hidden and keep their folders.
												if (
													($settings?.folderGroup ?? 'none') === 'none' &&
													folderSections.some((section) => section.folderIds.includes(id))
												) {
													saveFolderListSettings({
														folderSections: placeInSection(folderSections, id)
													});
												}
												if (folders[id].parent_id === null || folders[id].shared) {
													return;
												}

												const res = await updateFolderParentIdById(
													localStorage.token,
													id,
													null
												).catch((error) => {
													toast.error(`${error}`);
													return null;
												});

												if (res) {
													updateFolderDetails(id, res);
													await initFolders();
												}
											}
										}}
									>
										<svelte:fragment slot="action">
											<Dropdown bind:show={showFoldersMenu} align="start">
												<Tooltip content={$i18n.t('More')}>
													<button
														type="button"
														class="flex items-center justify-center w-7 h-7 rounded-lg text-base-300 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400 transition-colors duration-100"
														aria-label={$i18n.t('More')}
													>
														<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
													</button>
												</Tooltip>

												<div slot="content">
													<DropdownMenu className="min-w-[10.625rem]">
														{#each folderListMenus as menu (menu.key)}
															{@const current =
																menu.choices.find(
																	(choice) =>
																		choice.value ===
																		($settings as Record<string, unknown> | undefined)?.[menu.key]
																) ?? menu.choices[0]}
															<DropdownSub
																contentClass="select-none z-50 max-h-80 overflow-y-auto"
																maxWidth={320}
																sideOffset={6}
															>
																<button
																	slot="trigger"
																	type="button"
																	class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
																>
																	<span class="min-w-0 flex-1 truncate text-start"
																		>{menu.label}</span
																	>
																	<span class="truncate text-base-500 dark:text-base-400"
																		>{current.label}</span
																	>
																	<ChevronRight
																		className="size-3.5 shrink-0 text-base-400 rtl:rotate-180"
																	/>
																</button>
																{#each menu.choices as choice (choice.value)}
																	<button
																		type="button"
																		role="menuitemradio"
																		aria-checked={choice.value === current.value}
																		on:click={() => {
																			showFoldersMenu = false;
																			if (choice.value !== current.value)
																				setFolderListView(menu.key, choice.value);
																		}}
																	>
																		<span class="flex-1 text-start">{choice.label}</span>
																		{#if choice.value === current.value}<CheckIcon
																				className="size-3! shrink-0"
																			/>{/if}
																	</button>
																{/each}
															</DropdownSub>
														{/each}
														<hr class="border-base-50/30 dark:border-base-800/30" />
														<button
															class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
															on:click={() => {
																showFoldersMenu = false;
																createFolderSection();
															}}
														>
															<PlusIcon className="size-3.5" />
															<div class="flex items-center">{$i18n.t('New section')}</div>
														</button>
														<hr class="border-base-50/30 dark:border-base-800/30" />
														{@render sectionVisibilityItems(
															'folders',
															() => (showFoldersMenu = false)
														)}
													</DropdownMenu>
												</div>
											</Dropdown>

											{#if directoryMachines.length}
												<Dropdown align="start" closeOnSelect>
													<Tooltip content={$i18n.t('New Folder')}>
														<button
															type="button"
															class="flex items-center justify-center w-7 h-7 rounded-lg text-base-300 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400 transition-colors duration-100"
															aria-label={$i18n.t('New Folder')}
														>
															<PlusIcon className="size-3.5" />
														</button>
													</Tooltip>

													<div slot="content">
														<DropdownMenu className="min-w-[10.625rem]">
															<button type="button" on:click={() => (showCreateFolderModal = true)}>
																<NewFolderAlt />
																{$i18n.t('New Folder')}
															</button>
															<button type="button" on:click={() => (showOpenDirectory = true)}>
																<FolderOpen />
																{$i18n.t('Open directory')}
															</button>
														</DropdownMenu>
													</div>
												</Dropdown>
											{/if}
										</svelte:fragment>
										<Folders
											bind:folderRegistry
											bind:renamingSectionId
											{folders}
											{shiftKey}
											onFolderUnreadCounts={applyFolderUnreadCounts}
											onDelete={(folderId) => {
												for (const childId of Object.keys(folders)) {
													let parentId = childId;
													while (parentId && parentId !== folderId)
														parentId = folders[parentId]?.parent_id;
													if (parentId) removeFolderState(childId);
												}
												let id = $selectedFolder?.id;
												while (id && id !== folderId) id = folders[id]?.parent_id;
												if (id) selectedFolder.set(null);
												initChatList();
											}}
											on:update={() => {
												initChatList();
											}}
											on:import={(e) => {
												const { folderId, items } = e.detail;
												importChatHandler(items, false, folderId);
											}}
											on:change={async () => {
												initChatList();
											}}
										/>
									</SidebarSection>
								{:else}
									<SidebarSection
										id="sidebar-chats"
										name={$i18n.t('Chats')}
										on:change={async (e) => {
											selectedFolder.set(null);
										}}
										on:import={(e) => {
											importChatHandler(e.detail);
										}}
										on:drop={async (e) => {
											const { type, id, item } = e.detail;

											if (type === 'chat') {
												let chat = await getChatById(localStorage.token, id).catch((error) => {
													return null;
												});
												if (!chat && item) {
													if (!canImportChats) {
														toast.error($i18n.t('Access prohibited'));
														return;
													}

													chat = await importChats(localStorage.token, [
														{
															chat: item.chat,
															meta: item?.meta ?? {},
															pinned: false,
															folder_id: null,
															created_at: item?.created_at ?? null,
															updated_at: item?.updated_at ?? null
														}
													]);
												}

												if (chat) {
													console.log(chat);
													if (!chat.folder_id && !chat.pinned) {
														return;
													}

													if (chat.folder_id) {
														const res = await updateChatFolderIdById(
															localStorage.token,
															chat.id,
															null
														).catch((error) => {
															toast.error(`${error}`);
															return null;
														});

														folderRegistry[chat.folder_id]?.setFolderItems();

														if (res) {
															updateFolderChatLists(res, null);
															chat = res;
														}
													}

													if (chat.pinned) {
														const res = await toggleChatPinnedStatusById(
															localStorage.token,
															chat.id
														);
													}

													await initChatList();
													void refreshFolderChatLists();
												}
											} else if (type === 'folder') {
												if (folders[id].parent_id === null || folders[id].shared) {
													return;
												}

												const res = await updateFolderParentIdById(
													localStorage.token,
													id,
													null
												).catch((error) => {
													toast.error(`${error}`);
													return null;
												});

												if (res) {
													await initFolders();
												}
											}
										}}
									>
										<svelte:fragment slot="action">
											<Dropdown bind:show={showChatsMenu} align="start">
												<Tooltip content={$i18n.t('More')}>
													<button
														type="button"
														class="flex items-center justify-center w-7 h-7 rounded-lg text-base-300 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400 transition-colors duration-100"
														aria-label={$i18n.t('More')}
													>
														<MoreHorizontalIcon className="size-3.5" strokeWidth="2" />
													</button>
												</Tooltip>

												<div slot="content">
													<DropdownMenu className="min-w-[10.625rem]">
														{#each chatListMenus as menu (menu.key)}
															{@const current = menu.choices.find(
																(choice) => choice.value === $chatListView[menu.key]
															)}
															<DropdownSub
																contentClass="select-none z-50 max-h-80 overflow-y-auto"
																maxWidth={320}
																sideOffset={6}
															>
																<button
																	slot="trigger"
																	type="button"
																	class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden"
																>
																	<span class="min-w-0 flex-1 truncate text-start"
																		>{menu.label}</span
																	>
																	<span class="truncate text-base-500 dark:text-base-400"
																		>{current?.label}</span
																	>
																	<ChevronRight
																		className="size-3.5 shrink-0 text-base-400 rtl:rotate-180"
																	/>
																</button>
																{#each menu.choices as choice (choice.value)}
																	<button
																		type="button"
																		role="menuitemradio"
																		aria-checked={choice.value === current?.value}
																		on:click={() => {
																			showChatsMenu = false;
																			if (choice.value !== current?.value) {
																				setChatListView(localStorage.token, {
																					[menu.key]: choice.value
																				});
																			}
																		}}
																	>
																		<span class="flex-1 text-start">{choice.label}</span>
																		{#if choice.value === current?.value}<CheckIcon
																				className="size-3! shrink-0"
																			/>{/if}
																	</button>
																{/each}
															</DropdownSub>
														{/each}
														<hr class="border-base-50/30 dark:border-base-800/30" />
														<button
															class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] select-none cursor-pointer hover:bg-base-100 dark:hover:bg-base-900"
															on:click={markAllChatsReadHandler}
														>
															<CheckIcon className="size-3.5" />
															<div class="flex items-center">{$i18n.t('Mark all as read')}</div>
														</button>
														<hr class="border-base-50/30 dark:border-base-800/30" />
														{@render sectionVisibilityItems('chats', () => (showChatsMenu = false))}
													</DropdownMenu>
												</div>
											</Dropdown>
										</svelte:fragment>

										{#if $pinnedChats.length > 0}
											<div class="mb-1">
												<div class="flex flex-col space-y-1 rounded-xl">
													<Folder
														id="sidebar-pinned-chats"
														buttonClassName=" text-base-500"
														on:import={(e) => {
															importChatHandler(e.detail, true);
														}}
														on:drop={async (e) => {
															const { type, id, item } = e.detail;

															if (type === 'chat') {
																let chat = await getChatById(localStorage.token, id).catch(
																	(error) => {
																		return null;
																	}
																);
																if (!chat && item) {
																	if (!canImportChats) {
																		toast.error($i18n.t('Access prohibited'));
																		return;
																	}

																	chat = await importChats(localStorage.token, [
																		{
																			chat: item.chat,
																			meta: item?.meta ?? {},
																			pinned: false,
																			folder_id: null,
																			created_at: item?.created_at ?? null,
																			updated_at: item?.updated_at ?? null
																		}
																	]);
																}

																if (chat) {
																	console.log(chat);
																	if (chat.folder_id) {
																		const res = await updateChatFolderIdById(
																			localStorage.token,
																			chat.id,
																			null
																		).catch((error) => {
																			toast.error(`${error}`);
																			return null;
																		});

																		if (res) {
																			updateFolderChatLists(res, null);
																			chat = res;
																		}
																	}

																	if (!chat.pinned) {
																		const res = await toggleChatPinnedStatusById(
																			localStorage.token,
																			chat.id
																		);
																	}

																	await initChatList();
																	void refreshFolderChatLists();
																}
															}
														}}
														name={$i18n.t('Pinned')}
													>
														<div
															class="ms-3 ps-1 mt-[0.0625rem] flex flex-col overflow-y-auto scrollbar-hidden border-s border-base-100 dark:border-base-900 text-base-700 dark:text-base-300"
															role="list"
														>
															{#each $pinnedChats as chat, idx (`pinned-chat-${chat?.id ?? idx}`)}
																<div role="listitem">
																	<ChatItem
																		className=""
																		id={chat.id}
																		title={chat.title}
																		createdAt={chat.created_at}
																		updatedAt={chat.updated_at}
																		lastReadAt={chat.last_read_at}
																		active={chat.active ?? false}
																		pendingApproval={chat.pending_approval ?? false}
																		{shiftKey}
																		selected={selectedChatId === chat.id}
																		on:select={() => {
																			selectedChatId = chat.id;
																		}}
																		on:unselect={() => {
																			selectedChatId = null;
																		}}
																		on:change={async () => {
																			initChatList();
																		}}
																		onReadStateChange={applyChatReadState}
																		on:tag={(e) => {
																			const { type, name } = e.detail;
																			tagEventHandler(type, name, chat.id);
																		}}
																	/>
																</div>
															{/each}
														</div>
													</Folder>
												</div>
											</div>
										{/if}

										<div class=" flex-1 flex flex-col overflow-y-auto scrollbar-hidden">
											<div class="pt-1.5">
												{#if $chats}
													<div role="list">
														{#each $chats as chat, idx (`chat-${chat?.id ?? idx}`)}
															<div role="listitem">
																{#if idx === 0 || (idx > 0 && chat.time_range !== $chats[idx - 1].time_range)}
																	<h3
																		class="w-full ps-2.5 text-xs text-base-500 dark:text-base-500 font-normal {idx ===
																		0
																			? ''
																			: 'pt-4'} pb-1"
																	>
																		{$i18n.t(chat.time_range)}
																		<!-- localisation keys for time_range to be recognized from the i18next parser (so they don't get automatically removed):
							{$i18n.t('Today')}
							{$i18n.t('Yesterday')}
							{$i18n.t('Previous 7 days')}
							{$i18n.t('Previous 30 days')}
							{$i18n.t('January')}
							{$i18n.t('February')}
							{$i18n.t('March')}
							{$i18n.t('April')}
							{$i18n.t('May')}
							{$i18n.t('June')}
							{$i18n.t('July')}
							{$i18n.t('August')}
							{$i18n.t('September')}
							{$i18n.t('October')}
							{$i18n.t('November')}
							{$i18n.t('December')}
							-->
																	</h3>
																{/if}

																<ChatItem
																	className=""
																	id={chat.id}
																	title={chat.title}
																	createdAt={chat.created_at}
																	updatedAt={chat.updated_at}
																	lastReadAt={chat.last_read_at}
																	archived={chat.archived === true}
																	active={chat.active ?? false}
																	pendingApproval={chat.pending_approval ?? false}
																	{shiftKey}
																	selected={selectedChatId === chat.id}
																	on:select={() => {
																		selectedChatId = chat.id;
																	}}
																	on:unselect={() => {
																		selectedChatId = null;
																	}}
																	on:change={async () => {
																		initChatList();
																	}}
																	onReadStateChange={applyChatReadState}
																	on:tag={(e) => {
																		const { type, name } = e.detail;
																		tagEventHandler(type, name, chat.id);
																	}}
																/>
															</div>
														{/each}
													</div>

													{#if chatListReady && !allChatsLoaded}
														<Loader
															on:visible={(e) => {
																if (!chatListLoading) {
																	loadMoreChats();
																}
															}}
														>
															<div
																class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2"
															>
																<Spinner className=" size-4" />
																<div class=" ">{$i18n.t('Loading...')}</div>
															</div>
														</Loader>
													{/if}
												{:else}
													<div
														class="w-full flex justify-center py-1 text-xs animate-pulse items-center gap-2"
													>
														<Spinner className=" size-4" />
														<div class=" ">{$i18n.t('Loading...')}</div>
													</div>
												{/if}
											</div>
										</div>
									</SidebarSection>
								{/if}
							</div>
						{/each}
					</div>
				</div>

				<div
					class="px-1 pt-1 pb-[max(0.375rem,calc(env(safe-area-inset-bottom)/2))] sticky bottom-0 z-10 -mt-2 sidebar"
				>
					{#if !inboxOpened && $selectedChatIds.size > 0}
						<div
							class="flex items-center justify-between gap-1 px-2 py-0.5 text-[0.6875rem] text-base-500 dark:text-base-400"
							aria-busy={$selectionBusy}
						>
							<span role="status"
								>{$i18n.t('{{count}} selected', { count: $selectedChatIds.size })}</span
							>
							<div class="flex items-center gap-0.5">
								{#if $visibleControls['chat.archive']}
									<Tooltip content={$i18n.t('Archive')}>
										<button
											type="button"
											aria-label={$i18n.t('Archive selected chats')}
											disabled={$selectionBusy}
											class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-900 dark:hover:text-base-100 disabled:opacity-40"
											on:click={() => applySelectedChatAction('archive', [...$selectedChatIds])}
										>
											<ArchiveBoxIcon className="size-3.5" strokeWidth="1.7" />
										</button>
									</Tooltip>
								{/if}
								{#if canDeleteChats}
									<Tooltip content={$i18n.t('Delete')}>
										<button
											type="button"
											aria-label={$i18n.t('Delete selected chats')}
											disabled={$selectionBusy}
											class="flex size-6 items-center justify-center rounded-md hover:bg-base-100 hover:text-base-900 dark:hover:bg-base-900 dark:hover:text-base-100 disabled:opacity-40"
											on:click={() => {
												deleteSelectedIds = [...$selectedChatIds];
												showDeleteSelectedConfirm = true;
											}}
										>
											<GarbageBinIcon className="size-3.5" strokeWidth="1.7" />
										</button>
									</Tooltip>
								{/if}
								<Tooltip content={$i18n.t('Clear selection')}>
									<button
										type="button"
										disabled={$selectionBusy}
										class="flex h-6 items-center justify-center rounded-md hover:text-base-900 dark:hover:text-base-100 disabled:opacity-40 text-base-500 dark:text-base-400 px-0"
										aria-label={$i18n.t('Clear selection')}
										on:click={chatSelection.clear}
									>
										<XMarkIcon className="size-3.5" strokeWidth="1.7" />
									</button>
								</Tooltip>
							</div>
						</div>
					{/if}
					<div
						class=" sidebar-bg-gradient-to-t bg-linear-to-t from-base-50 dark:from-base-950 to-transparent from-50% pointer-events-none absolute inset-0 -z-10 -mt-6"
					></div>
					<div class="flex flex-col">
						{#if $user !== undefined && $user !== null}
							<UserMenu
								role={$user?.role}
								profile={$config?.features?.enable_user_status ?? true}
								className="w-[calc(var(--sidebar-width)-1rem)]"
								style={$mobile ? `--sidebar-width: ${mobileWidth}px;` : ''}
							>
								<svelte:fragment slot="sidebar">{@render sectionChecklist()}</svelte:fragment>
								<button
									type="button"
									class=" flex items-center rounded-xl py-1.5 px-1.5 w-full hover:bg-base-100 dark:hover:bg-base-900 transition"
								>
									<div class=" self-center me-3 relative flex-shrink-0">
										<img
											src={`${WEBUI_API_BASE_URL}/users/${$user?.id}/profile/image`}
											class="size-5.5 object-cover rounded-full"
											alt={$i18n.t('Open User Profile Menu')}
											aria-label={$i18n.t('Open User Profile Menu')}
										/>

										{#if $config?.features?.enable_user_status}
											<div class="absolute -bottom-0.5 -end-0.5">
												<span class="relative flex size-2.5">
													<span
														class="relative inline-flex size-2.5 rounded-full {true
															? 'bg-green-500'
															: 'bg-base-300 dark:bg-base-700'} border-2 border-base-0 dark:border-base-900"
													></span>
												</span>
											</div>
										{/if}
									</div>
									<div class=" self-center font-normal truncate">{$user?.name}</div>
								</button>
							</UserMenu>
						{/if}
					</div>
				</div>
			</div>
		</div>

		{#if !$mobile && visible}
			<div
				class="relative flex items-center justify-center group border-e border-base-50 dark:border-base-850/30 hover:border-base-200 dark:hover:border-base-800 transition z-20 bg-transparent p-0 appearance-none"
				id="sidebar-resizer"
				on:pointerdown={resizeStartHandler}
				on:keydown={resizeKeyHandler}
				role="separator"
				tabindex="0"
				aria-label={$i18n.t('Resize panel')}
				aria-orientation="vertical"
				aria-valuenow={$sidebarWidth}
				aria-valuemin={MIN_WIDTH}
				aria-valuemax={MAX_WIDTH}
			>
				<div
					class=" absolute -start-1.5 -end-1.5 -top-0 -bottom-0 z-20 cursor-col-resize bg-transparent"
					style="touch-action: none;"
				></div>
			</div>
		{/if}
	{/if}
</MobileSwipePanel>

<style>
	@media (max-width: 767px) {
		#sidebar {
			will-change: transform;
			touch-action: pan-y;
		}
	}
</style>
