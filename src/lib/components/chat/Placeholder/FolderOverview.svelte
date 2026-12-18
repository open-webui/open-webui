<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { goto } from '$app/navigation';
	// @ts-expect-error The installed SortableJS package has no type declarations.
	import Sortable from 'sortablejs';

	import { config, folders, machines, mobile, models, teams, user } from '$lib/stores';
	import { machineIdOf, modelNameFromId, shortenHome } from '$lib/utils/machines';
	import FolderShareModal from '$lib/components/layout/Sidebar/Folders/FolderShareModal.svelte';
	import {
		folderStates,
		folderChatPageKey,
		loadFolderChatPage,
		type FolderDetails
	} from '$lib/stores/folderStates';
	import type { FolderAutomation } from '$lib/apis/automations';
	import { getTasks, type Task } from '$lib/apis/tasks';
	import {
		getRecentFiles,
		type MachineFileSearchResult,
		type MachineTarget
	} from '$lib/apis/machines';
	import { taskStatusDef } from '$lib/utils/tasks';
	import StatusIcon from './FolderStatusIcon.svelte';
	import type { AppLayoutContext } from '$lib/types';
	import type { WorkspaceChat } from '$lib/utils/folders';
	import { openFolderChat } from './folderChat';
	import FolderChatLink from './FolderChatLink.svelte';
	import NotesIcon from '$lib/components/layout/Sidebar/icons/Notes.svelte';
	import CanvasIcon from '$lib/components/icons/Canvas.svelte';
	import ArtifactIcon from '$lib/components/icons/Cube.svelte';
	import type { FolderLibraryItem } from '$lib/apis/folders';

	import Emoji from '$lib/components/common/Emoji.svelte';
	import Textarea from '$lib/components/common/Textarea.svelte';
	import EmojiPicker from '$lib/components/common/EmojiPicker.svelte';
	import ChevronRight from '$lib/components/layout/Sidebar/icons/ChevronRight.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import Icon from '$lib/components/chat/FileNav/Icon.svelte';
	import { fileIconName } from '$lib/components/chat/FileNav/fileIcon';
	import type { OpenMachinePath } from '$lib/components/chat/Messages/machinePaths';
	import TeamIcon from '$lib/components/teams/TeamIcon.svelte';
	import TeamItemIcon from '$lib/components/teams/TeamItemIcon.svelte';
	import { getUserInfoById } from '$lib/apis/users';
	import { getGroupInfoById } from '$lib/apis/groups';
	import Group from '$lib/components/icons/Group.svelte';
	import { WEBUI_API_BASE_URL } from '$lib/constants';

	const i18n = getContext<any>('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	export let folder: FolderDetails;
	export let readOnly = false;
	export let iconSaving = false;
	export let onIcon: (icon: string | null) => void = () => {};
	// Saves fields of the folder's data, such as its summary, description and section order.
	export let onSave: (data: Record<string, unknown>) => void = () => {};
	export let onEdit: () => void = () => {};
	export let onKnowledge: () => void = () => {};
	// The folder's machine; null when its files can't be opened.
	export let filesTarget: MachineTarget | null = null;
	/** Opens a directory in a Files tab, or a file in its own. */
	export let onOpenFiles: OpenMachinePath = () => {};
	// The folder page's loaded library and automations; null when the feature is off.
	export let library: FolderLibraryItem[] | null = null;
	export let automations: FolderAutomation[] | null = null;
	// Editors can make the first one there; others only need it once there is something to see.
	$: showAutomations = !!automations && (!readOnly || automations.length > 0);

	// As many as the sidebar's first page of a folder's chats (folderStates).
	const RECENT = 10;

	// The sidebar's order: unread first, then most recently updated. Its cached page is reused.
	$: folderState = $folderStates[folder.id];
	$: chatPage = folderState?.chatPages[folderChatPageKey()];
	$: chats = ((chatPage?.chats ?? []) as WorkspaceChat[]).slice(0, RECENT);
	// Without the guard a 403/404 folder would reload forever.
	$: if (folderState && (!chatPage || chatPage.dirty))
		loadFolderChatPage(getAccessToken(), folder.id).catch(() => {});

	// Open tasks, newest first, when tasks are on.
	let tasks: Task[] = [];
	let tasksFor = '';
	$: if ($config?.features?.enable_tasks && folder.id !== tasksFor) {
		tasksFor = folder.id;
		tasks = [];
		const folderId = folder.id;
		getTasks(getAccessToken(), {
			folder_id: folderId,
			category: ['backlog', 'todo', 'in_progress', 'waiting', 'none'],
			sort_by: 'updated_at'
		})
			.then((page) => {
				if (folder.id === folderId) tasks = page.tasks.slice(0, RECENT);
			})
			.catch(() => {});
	}

	// What changed last anywhere in the folder's directory, without hidden or ignored files.
	let files: MachineFileSearchResult[] = [];
	let filesFor = '';
	$: if (`${folder.id}:${filesTarget?.selector}:${directory}` !== filesFor) {
		filesFor = `${folder.id}:${filesTarget?.selector}:${directory}`;
		const loadingFor = filesFor;
		files = [];
		if (filesTarget && directory)
			void getRecentFiles(filesTarget, directory, RECENT).then((recent) => {
				if (filesFor === loadingFor) files = recent;
			});
	}
	/** Where in the folder's directory a file is; empty when it is directly in it. */
	const parentOf = (file: MachineFileSearchResult) => {
		const root = directory.replace(/[\\/]+$/, '');
		return file.path.startsWith(root)
			? file.path.slice(root.length + 1, -file.name.length - 1)
			: '';
	};

	const libraryHref = (item: FolderLibraryItem) =>
		`/${{ note: 'notes', canvas: 'canvases', artifact: 'artifacts' }[item.type]}/${item.id}`;

	// Library items, tasks and the folder's automations open in a page tab.
	const openPage = (event: MouseEvent, href: string, label: string) => {
		if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)
			return;
		event.preventDefault();
		if (appLayout?.openPageTab) appLayout.openPageTab({ href, label });
		else void goto(href);
	};

	// A one-line summary under the name and a longer description, as on a Linear project.
	$: summary = (folder.data?.summary ?? '').trim();
	$: description = (folder.data?.description ?? '').trim();
	// Edited in place; the saved text comes back in when another folder opens or a save lands.
	let summaryDraft = '';
	let draft = '';
	let draftFor = '';
	$: if (`${folder.id}:${summary}:${description}` !== draftFor) {
		draftFor = `${folder.id}:${summary}:${description}`;
		summaryDraft = summary;
		draft = description;
	}
	const saveSummary = () => {
		if (summaryDraft.trim() !== summary) onSave({ summary: summaryDraft.trim() });
	};
	const saveDraft = () => {
		if (draft.trim() !== description) onSave({ description: draft.trim() });
	};
	$: subfolders = ($folders as FolderDetails[]).filter((child) => child.parent_id === folder.id);
	$: folderModels = (folder.data?.model_ids ?? []).map((id: string) => ({
		id,
		name: ($models ?? []).find((model) => model.id === id)?.name ?? modelNameFromId(id)
	}));
	$: knowledge = (folder.data?.files ?? []) as { id: string; name?: string; type?: string }[];
	$: directory = folder.data?.machine_id ? (folder.data?.working_directory ?? '') : '';
	$: machineName =
		($machines ?? []).find((machine) => machine.id === machineIdOf(folder.data))?.name ?? '';
	// Everyone the folder reaches: its owner, then everyone, teams, groups and people it's shared with.
	type SharedEntry = {
		key: string;
		kind: 'user' | 'group' | 'team' | 'anyone';
		id: string;
		name: string;
		edit: boolean;
		owner?: boolean;
		href?: string;
		team?: (typeof $teams)[number];
	};
	let names: Record<string, string> = {};
	const resolving = new Set<string>();
	const resolveNames = async (grants: { principal_type: string; principal_id: string }[]) => {
		const pending = grants.filter(
			(grant) =>
				(grant.principal_type === 'user' || grant.principal_type === 'group') &&
				grant.principal_id !== '*' &&
				!(grant.principal_id in names) &&
				!resolving.has(grant.principal_id)
		);
		pending.forEach((grant) => resolving.add(grant.principal_id));
		const found = await Promise.all(
			pending.map(async (grant) => {
				const info = await (grant.principal_type === 'user' ? getUserInfoById : getGroupInfoById)(
					getAccessToken(),
					grant.principal_id
				).catch(() => null);
				return [grant.principal_id, info?.name ?? ''] as const;
			})
		);
		names = { ...names, ...Object.fromEntries(found) };
	};
	$: grants = (folder.access_grants ?? []) as {
		principal_type: string;
		principal_id: string;
		permission: string;
	}[];
	$: void resolveNames([...grants, { principal_type: 'user', principal_id: owner }]);
	$: owner = folder.user_id ?? '';
	type ShareRow = {
		kind: 'anyone' | 'users' | 'groups';
		label: string;
		entries: SharedEntry[];
		names: string;
	};
	const access = (entry: SharedEntry) =>
		entry.owner ? $i18n.t('Owner') : entry.edit ? $i18n.t('Can edit') : $i18n.t('Can view');
	$: users = sharedWith.filter((entry) => entry.kind === 'user');
	$: groups = sharedWith.filter((entry) => entry.kind === 'group');
	$: shareRows = [
		...sharedWith
			.filter((entry) => entry.kind === 'anyone')
			.map((entry) => ({
				kind: 'anyone' as const,
				label: $i18n.t('Everyone'),
				entries: [entry],
				names: access(entry)
			})),
		...(users.length
			? [
					{
						kind: 'users' as const,
						label: $i18n.t('{{count}} users', { count: users.length }),
						entries: users,
						names: users.map((entry) => `${entry.name} · ${access(entry)}`).join('\n')
					}
				]
			: []),
		...(groups.length
			? [
					{
						kind: 'groups' as const,
						label: $i18n.t('{{count}} groups', { count: groups.length }),
						entries: groups,
						names: groups.map((entry) => `${entry.name} · ${access(entry)}`).join('\n')
					}
				]
			: [])
	];
	// Teams keep a row each, linking to the team, as before.
	$: teamEntries = sharedWith.filter((entry) => entry.kind === 'team');
	// Sharing is the folder owner's, as in the folder menu's Share.
	$: canShare = folder.user_id === $user?.id || $user?.role === 'admin';
	let showShare = false;
	$: sharedWith = ((): SharedEntry[] => {
		const byPrincipal = new Map<string, SharedEntry>();
		for (const grant of grants) {
			const kind =
				grant.principal_type === 'user' && grant.principal_id === '*'
					? 'anyone'
					: (grant.principal_type as SharedEntry['kind']);
			const key = `${kind}:${grant.principal_id}`;
			const team =
				kind === 'team' ? $teams.find((item) => item.id === grant.principal_id) : undefined;
			if (kind === 'team' && !team) continue;
			const entry = byPrincipal.get(key) ?? {
				key,
				kind,
				id: grant.principal_id,
				name:
					kind === 'anyone' ? $i18n.t('Everyone') : (team?.name ?? names[grant.principal_id] ?? ''),
				edit: false,
				team,
				href: team ? `/teams/${team.id}` : undefined
			};
			entry.edit ||= grant.permission === 'write';
			byPrincipal.set(key, entry);
		}
		const order = { anyone: 0, team: 1, group: 2, user: 3 };
		return [
			{
				key: `owner:${owner}`,
				kind: 'user',
				id: owner,
				name: names[owner] ?? '',
				edit: true,
				owner: true
			},
			...[...byPrincipal.values()]
				.filter((entry) => !(entry.kind === 'user' && entry.id === owner))
				.sort((a, b) => order[a.kind] - order[b.kind] || a.name.localeCompare(b.name))
		];
	})();

	// Folded groups are remembered per folder, as the team Overview remembers its own.
	const COLLAPSED = 'folder-overview-collapsed';
	let collapsed: Record<string, Record<string, boolean>> = (() => {
		try {
			return JSON.parse(localStorage.getItem(COLLAPSED) ?? '{}') ?? {};
		} catch {
			return {};
		}
	})();
	$: folded = collapsed[folder.id] ?? {};

	// The groups in the folder's own order, which its editors set by dragging a heading.
	// A saved order wins; a group it doesn't know yet takes its default place.
	const SECTIONS = [
		'description',
		'tasks',
		'chats',
		'knowledge',
		'library',
		'files',
		'automations',
		'models'
	];
	$: sectionOrder = SECTIONS.reduce(
		(order, id, index) =>
			order.includes(id) ? order : [...order.slice(0, index), id, ...order.slice(index)],
		((folder.data?.overview_order ?? []) as string[])
			.map((id) => (id === 'notes' ? 'library' : id))
			.filter((id) => SECTIONS.includes(id))
	);
	// Description is always there for editors, like the team's Pinned; a placeholder until it's written.
	$: shownSections = sectionOrder.filter(
		(id) =>
			({
				description: !!description || !readOnly,
				chats: chats.length > 0,
				tasks: tasks.length > 0,
				library: !!library?.length,
				files: files.length > 0,
				automations: !!automations?.length,
				models: folderModels.length > 0,
				knowledge: knowledge.length > 0
			})[id]
	);
	// Literal $i18n.t calls, so i18n:parse keeps the keys.
	$: sectionLabels = {
		description: $i18n.t('Description'),
		chats: $i18n.t('Chats'),
		tasks: $i18n.t('Tasks'),
		library: $i18n.t('Library'),
		files: $i18n.t('Files'),
		automations: $i18n.t('Automations'),
		models: $i18n.t('Models'),
		knowledge: $i18n.t('Knowledge')
	} as Record<string, string>;

	const sortableSections = (node: HTMLElement, disabled: boolean) => {
		if ($mobile) return;
		const sortable = new Sortable(node, {
			animation: 150,
			ghostClass: 'opacity-40',
			draggable: '[data-section-id]',
			handle: '[data-section-handle]',
			dataIdAttr: 'data-section-id',
			disabled,
			onEnd: ({ item, from, oldIndex, newIndex }: any) => {
				if (oldIndex === newIndex) return;
				const visibleOrder: string[] = sortable.toArray();
				// Put the node back so Svelte's keyed each does the move.
				from.insertBefore(item, from.children[oldIndex + (oldIndex < newIndex ? 0 : 1)] ?? null);

				// Empty groups keep their slots; shown ones fill the rest in the new order.
				const queue = [...visibleOrder];
				const next = sectionOrder.map((id) => (visibleOrder.includes(id) ? queue.shift()! : id));
				folder = { ...folder, data: { ...folder.data, overview_order: next } };
				onSave({ overview_order: next });
			}
		});
		return {
			update: (next: boolean) => sortable.option('disabled', next),
			destroy: () => sortable.destroy()
		};
	};
	const toggleCollapsed = (group: string) => {
		const { [group]: wasFolded, ...rest } = collapsed[folder.id] ?? {};
		const next = wasFolded ? rest : { ...rest, [group]: true };
		const { [folder.id]: _, ...others } = collapsed;
		collapsed = Object.keys(next).length ? { ...others, [folder.id]: next } : others;
		try {
			localStorage.setItem(COLLAPSED, JSON.stringify(collapsed));
		} catch {
			/* Storage is optional. */
		}
	};

	// The team Overview's rows and rail.
	const overviewRow =
		'group -mx-2 flex min-h-8 items-center gap-2 rounded-xl px-2 py-[0.375rem] text-start text-[0.8125rem] leading-5 text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0';
	const groupRow =
		'group flex min-h-8 items-center gap-2 py-[0.375rem] text-start text-[0.8125rem] leading-5 text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0';
	// Models aren't links, so their rows don't darken.
	const plainRow =
		'flex min-h-8 items-center gap-2 py-[0.375rem] text-[0.8125rem] leading-5 text-base-800 dark:text-base-200';
	// The rail's rows sit closer than the main column's, as in the team Overview's sidebar.
	const railRow =
		'group -mx-2 flex h-7 items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0';
	const railPlain = 'flex h-7 items-center gap-2 text-[0.8125rem] text-base-800 dark:text-base-200';
	const railLabel = 'mb-1 text-[0.6875rem] text-base-400 dark:text-base-500';
	const railIcon =
		'flex size-4 shrink-0 items-center justify-center text-base-400 dark:text-base-500';
</script>

{#snippet folderIcon(className: string)}
	{#if folder.meta?.icon}
		<Emoji shortCode={folder.meta.icon} {className} />
	{:else}
		<Icon name="folder" class="size-3.75" />
	{/if}
{/snippet}

<!-- The team Overview's group heading: the sidebar's Section heading, whose chevron shows on hover. -->
{#snippet groupHeader(group: string, label: string)}
	<!-- Editors drag a group by its heading to reorder the Overview. -->
	<div class="flex h-6 items-center" data-section-handle>
		<h3 class="flex h-full">
			<button
				type="button"
				class="group flex h-full items-center gap-1 text-xs text-base-400 transition-colors duration-100 hover:text-base-500 dark:text-base-500 dark:hover:text-base-400"
				aria-expanded={!folded[group]}
				on:click={() => toggleCollapsed(group)}
			>
				<span>{label}</span>
				<span
					class="flex opacity-0 transition-all duration-100 group-hover:opacity-100 group-focus-visible:opacity-100"
					style="transform: rotate({folded[group] ? '0deg' : '90deg'})"
				>
					<ChevronRight className="size-[0.6875rem]" />
				</span>
			</button>
		</h3>
	</div>
{/snippet}

{#snippet shareRow(row: ShareRow)}
	{#if row.kind === 'users'}
		<span class="flex -space-x-1.5">
			{#each row.entries.slice(0, 5) as entry (entry.key)}
				<img
					class="size-5 rounded-full object-cover ring-2 ring-base-0 dark:ring-base-900"
					src={`${WEBUI_API_BASE_URL}/users/${entry.id}/profile/image`}
					alt=""
				/>
			{/each}
		</span>
	{:else}
		<span class={railIcon}>
			{#if row.kind === 'groups'}
				<Group className="size-3.5" strokeWidth="1.5" />
			{:else}
				<Icon name="globe" class="size-3.5" />
			{/if}
		</span>
	{/if}
	<span class="min-w-0 flex-1 truncate text-start">{row.label}</span>
{/snippet}

<!-- The team Overview for a folder, as a Linear project opens on its Overview. -->
<div class="h-full overflow-y-auto scrollbar-hover">
	<div
		class="w-full px-2.5 text-sm md:px-3.5"
		style="padding-bottom: calc(var(--folder-composer-space, 0px) + 3rem)"
	>
		<div class="grid w-full gap-7 pt-1 @2xl:grid-cols-[minmax(0,1fr)_16rem]">
			<div class="min-w-0">
				<div class="flex items-center gap-3">
					{#if readOnly}
						<span
							class="flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg bg-base-1000/[0.035] text-base-500 dark:bg-base-0/[0.06] dark:text-base-400"
							>{@render folderIcon('size-[0.9375rem]')}</span
						>
					{:else}
						<EmojiPicker side="bottom" selected={folder.meta?.icon || null} onSubmit={onIcon}>
							<button
								type="button"
								class="flex size-[1.875rem] shrink-0 items-center justify-center rounded-lg bg-base-1000/[0.035] text-base-500 transition-colors hover:text-base-700 disabled:opacity-50 dark:bg-base-0/[0.06] dark:text-base-400 dark:hover:text-base-200"
								aria-label={$i18n.t('Change folder icon')}
								title={$i18n.t('Change folder icon')}
								disabled={iconSaving}
							>
								{@render folderIcon('size-[0.9375rem]')}
							</button>
						</EmojiPicker>
					{/if}
					<h2 class="min-w-0 truncate text-xl font-medium text-base-900 dark:text-base-0">
						{folder.name}
					</h2>
				</div>
				{#if readOnly}
					{#if summary}
						<p class="mt-1.5 text-[0.8125rem] leading-relaxed text-base-600 dark:text-base-300">
							{summary}
						</p>
					{/if}
				{:else}
					<!-- Wraps and grows as it's written; Enter still ends the edit. -->
					<Textarea
						bind:value={summaryDraft}
						ariaLabel={$i18n.t('Summary')}
						placeholder={$i18n.t('Add a short summary…')}
						className="mt-1.5 block w-full resize-none bg-transparent text-[0.8125rem] leading-relaxed text-base-600 outline-hidden placeholder:text-base-400 dark:text-base-300 dark:placeholder:text-base-500"
						onBlur={saveSummary}
						onKeydown={(event) => {
							if (event.key === 'Enter' && !event.isComposing) {
								event.preventDefault();
								(event.currentTarget as HTMLTextAreaElement).blur();
							}
						}}
					/>
				{/if}

				<div class="mt-5 flex flex-col gap-4" use:sortableSections={readOnly}>
					{#each shownSections as id (id)}
						<section data-section-id={id}>
							{@render groupHeader(id, sectionLabels[id])}
							{#if !folded[id]}
								{#if id === 'description'}
									{#if readOnly}
										<p
											class="py-1.5 text-[0.8125rem] leading-relaxed whitespace-pre-line text-base-600 dark:text-base-300"
										>
											{description}
										</p>
									{:else}
										<!-- Two lines tall before it grows: 13px text × 1.625 leading, plus its 6px padding top and bottom. -->
										<Textarea
											bind:value={draft}
											minSize={2 * 13 * 1.625 + 12}
											ariaLabel={$i18n.t('Description')}
											placeholder={$i18n.t('Add description')}
											className="block w-full resize-none bg-transparent py-1.5 text-[0.8125rem] leading-relaxed text-base-600 outline-hidden placeholder:text-base-400 dark:text-base-300 dark:placeholder:text-base-500"
											onBlur={saveDraft}
										/>
									{/if}
								{:else if id === 'chats'}
									<ul class="py-0.5">
										{#each chats as chat (chat.id)}
											<li class={groupRow}>
												<span class={railIcon}><Icon name="chat-bubble" class="size-3.5" /></span>
												<FolderChatLink
													chatId={chat.id}
													title={chat.title}
													className="min-w-0 truncate"
													onclick={(event) => openFolderChat(chat, appLayout, event)}
												/>
											</li>
										{/each}
									</ul>
								{:else if id === 'tasks'}
									<ul class="py-0.5">
										{#each tasks as task (task.id)}
											<li>
												<a
													href="/tasks/{task.id}"
													class={groupRow}
													on:click={(event) =>
														openPage(event, `/tasks/${task.id}`, `#${task.number} ${task.title}`)}
												>
													<span class={railIcon}
														><StatusIcon
															glyph={taskStatusDef(task, (key) => $i18n.t(key)).glyph}
															color={taskStatusDef(task, (key) => $i18n.t(key)).color}
															emoji={taskStatusDef(task, (key) => $i18n.t(key)).icon}
															dot={!taskStatusDef(task, (key) => $i18n.t(key)).glyph}
														/></span
													>
													<span class="shrink-0 text-base-400 tabular-nums dark:text-base-500"
														>#{task.number}</span
													>
													<span class="min-w-0 truncate">{task.title}</span>
												</a>
											</li>
										{/each}
									</ul>
								{:else if id === 'library'}
									<ul class="py-0.5">
										{#each (library ?? []).slice(0, RECENT) as item (item.id)}
											<li>
												<a
													href={libraryHref(item)}
													class={groupRow}
													on:click={(event) => openPage(event, libraryHref(item), item.title)}
												>
													<span class={railIcon}>
														{#if item.type === 'canvas'}
															<CanvasIcon className="size-3.5" />
														{:else if item.type === 'artifact'}
															<ArtifactIcon className="size-3.5" />
														{:else}
															<NotesIcon className="size-3.5" strokeWidth="1.5" />
														{/if}
													</span>
													<span class="min-w-0 truncate">{item.title}</span>
												</a>
											</li>
										{/each}
									</ul>
								{:else if id === 'files'}
									<ul class="py-0.5">
										{#each files as file (file.path)}
											<li>
												<button
													type="button"
													class="{groupRow} w-full"
													title={file.path}
													on:click={() =>
														filesTarget && onOpenFiles(filesTarget, file.path, file.type)}
												>
													<span class={railIcon}
														><Icon
															name={file.type === 'directory' ? 'folder' : fileIconName(file.name)}
															class="size-3.5"
														/></span
													>
													<span class="max-w-full shrink-0 truncate">{file.name}</span>
													<span class="min-w-0 truncate text-xs text-base-400 dark:text-base-500"
														>{parentOf(file)}</span
													>
												</button>
											</li>
										{/each}
									</ul>
								{:else if id === 'automations'}
									<ul class="py-0.5">
										{#each (automations ?? []).slice(0, RECENT) as automation (automation.id)}
											<li>
												<a
													href="/automations/{automation.id}"
													class={groupRow}
													on:click={(event) =>
														openPage(event, `/automations/${automation.id}`, automation.name)}
												>
													<span class={railIcon}><Icon name="clock" class="size-3.5" /></span>
													<span class="min-w-0 truncate">{automation.name}</span>
												</a>
											</li>
										{/each}
									</ul>
								{:else if id === 'models'}
									<!-- The models new chats here start with. -->
									<ul class="py-0.5">
										{#each folderModels as model (model.id)}
											<li class={plainRow}>
												<TeamItemIcon type="model" item={model} />
												<span class="min-w-0 truncate">{model.name}</span>
											</li>
										{/each}
									</ul>
								{:else if id === 'knowledge'}
									<ul class="py-0.5">
										{#each knowledge as item, index (`${item.type ?? 'file'}:${item.id ?? index}`)}
											<li>
												<button type="button" class="{groupRow} w-full" on:click={onKnowledge}>
													{#if item.type === 'collection'}
														<TeamItemIcon
															type="knowledge"
															item={{ id: item.id, name: item.name ?? '' }}
														/>
													{:else}
														<span class={railIcon}><Icon name="page" class="size-3.5" /></span>
													{/if}
													<span class="min-w-0 truncate">{item.name}</span>
												</button>
											</li>
										{/each}
									</ul>
								{/if}
							{/if}
						</section>
					{/each}
				</div>
			</div>

			<!-- Borderless rail, as on the team Overview. -->
			<aside class="flex flex-col gap-4">
				<!-- How the folder is shared, one row per kind: everyone, users, groups, teams.
					The folder owner (and admins) open the share dialog from any of them. -->
				<div>
					<div class={railLabel}>{$i18n.t('Access')}</div>
					{#each shareRows as row (row.kind)}
						{#if canShare}
							<button
								type="button"
								class="{railRow} w-full"
								title={row.names}
								on:click={() => (showShare = true)}
							>
								{@render shareRow(row)}
							</button>
						{:else}
							<div class="{railPlain} -mx-2 px-2" title={row.names}>
								{@render shareRow(row)}
							</div>
						{/if}
					{/each}
					{#each teamEntries as entry (entry.key)}
						<a href="/teams/{entry.id}" class={railRow} title={access(entry)}>
							<span class={railIcon}
								>{#if entry.team}<TeamIcon team={entry.team} className="size-3.5" />{/if}</span
							>
							<span class="min-w-0 truncate">{entry.name}</span>
						</a>
					{/each}
				</div>

				{#if directory && !filesTarget}
					<div>
						<div class={railLabel}>{$i18n.t('Working Directory')}</div>
						<div class="{railPlain} -mx-2 px-2" title={directory}>
							<span class={railIcon}><Icon name="folder" class="size-3.5" /></span>
							<span class="min-w-0 truncate">{directory}</span>
						</div>
					</div>
				{/if}

				{#if filesTarget || showAutomations || !readOnly}
					<div>
						<div class={railLabel}>{$i18n.t('Go to')}</div>
						{#if filesTarget}
							{@const target = filesTarget}
							<button
								type="button"
								class="{railRow} h-auto! w-full items-start! py-1"
								title={[machineName, directory].filter(Boolean).join('\n') || undefined}
								on:click={() => onOpenFiles(target, directory, 'directory')}
							>
								<span class="{railIcon} mt-0.5"><Icon name="folder" class="size-3.5" /></span>
								<span class="flex min-w-0 flex-1 flex-col">
									<span class="flex items-baseline gap-2 leading-5">
										{$i18n.t('Files')}
										<span class="ms-auto min-w-0 truncate text-xs text-base-400 dark:text-base-500"
											>{machineName}</span
										>
									</span>
									{#if directory}
										<!-- Right to left, so a long path loses its start and keeps the directory's own name. -->
										<span
											dir="rtl"
											class="truncate text-left font-mono text-[0.6875rem] leading-4 text-base-400 dark:text-base-500"
											><bdi dir="ltr">{shortenHome(directory)}</bdi></span
										>
									{/if}
								</span>
							</button>
						{/if}
						{#if showAutomations}
							<a
								href="/automations/folders/{folder.id}"
								class={railRow}
								on:click={(event) =>
									openPage(event, `/automations/folders/${folder.id}`, $i18n.t('Automations'))}
							>
								<span class={railIcon}><Icon name="clock" class="size-3.5" /></span>
								<span class="min-w-0 flex-1 truncate">{$i18n.t('Automations')}</span>
								{#if automations?.length}
									<span class="text-xs text-base-400 tabular-nums dark:text-base-500"
										>{automations.length}</span
									>
								{/if}
							</a>
						{/if}
						{#if !readOnly}
							<button type="button" class="{railRow} w-full" on:click={onEdit}>
								<span class={railIcon}><SettingsAlt className="size-3.5" /></span>
								{$i18n.t('Edit Folder')}
							</button>
						{/if}
					</div>
				{/if}

				{#if subfolders.length}
					<div>
						<div class={railLabel}>{$i18n.t('Folders')}</div>
						{#each subfolders as child (child.id)}
							<a href="/folders/{child.id}" class={railRow}>
								<span class={railIcon}
									><TeamItemIcon
										type="folder"
										item={{ id: child.id, name: child.name, icon: child.meta?.icon }}
									/></span
								>
								<span class="min-w-0 truncate">{child.name}</span>
							</a>
						{/each}
					</div>
				{/if}
			</aside>
		</div>
	</div>
</div>

<FolderShareModal bind:show={showShare} {folder} />
