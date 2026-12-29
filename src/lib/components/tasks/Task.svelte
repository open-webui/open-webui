<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy, onMount } from 'svelte';
	import dayjs from 'dayjs';
	import { marked } from 'marked';
	import { toast } from 'svelte-sonner';
	import { page } from '$app/stores';
	import { WEBUI_NAME, chatTabRequest, selectedFolder, settings, socket, user } from '$lib/stores';
	import { getPageContext } from '$lib/utils/page';
	import {
		deleteTaskById,
		getTaskById,
		getTaskChats,
		getTaskHistory,
		updateTaskById,
		type Task,
		type TaskChanges,
		type TaskChat,
		type TaskHistoryEntry
	} from '$lib/apis/tasks';
	import { priorityDefs, priorityKey } from '$lib/utils/folders';
	import { formatDue, isOverdue, taskStatuses } from '$lib/utils/tasks';
	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import TaskStatusesModal from './TaskStatusesModal.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import RichTextInput from '$lib/components/common/RichTextInput.svelte';
	import Markdown from '$lib/components/chat/Messages/Markdown.svelte';
	import CommentsPanel from '$lib/components/comments/CommentsPanel.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import MoreHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import TaskAssignee from './TaskAssignee.svelte';
	import TaskDueDate from './TaskDueDate.svelte';
	import FolderTags from '$lib/components/chat/Placeholder/FolderTags.svelte';
	import TaskFolder from './TaskFolder.svelte';
	import TaskPriority from './TaskPriority.svelte';
	import TaskStatus from './TaskStatus.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');
	const { goto, active } = getPageContext();

	export let id: string;

	let task: Task | null = null;
	let missing = false;
	let history: TaskHistoryEntry[] = [];
	let chats: TaskChat[] = [];
	let title = '';
	let description = '';
	// What the editor opens with, and its own copy of what's typed.
	let descriptionStart: string | Record<string, unknown> = '';
	let descriptionCopy: { json: Record<string, unknown>; html: string } | null = null;
	let showDelete = false;
	let showStatuses = false;
	// The picker a key opened: s status, p priority, a assignee.
	let picker: 'status' | 'priority' | 'assignee' | null = null;

	const load = async () => {
		const next = await getTaskById(getAccessToken(), id).catch(() => null);
		if (!next) {
			missing = true;
			return;
		}
		setTask(next);
		void refreshSide();
	};
	const refreshSide = async () => {
		[history, chats] = await Promise.all([
			getTaskHistory(getAccessToken(), id).catch(() => history),
			getTaskChats(getAccessToken(), id).catch(() => chats)
		]);
	};
	// The editor's own copy, as a note's content is, unless the description was changed elsewhere (a model, the API).
	const descriptionSource = (next: Task) => {
		const saved = next.data?.description;
		return saved && saved.md === (next.description ?? '')
			? saved.json
			: (marked.parse(next.description ?? '') as string);
	};

	const setTask = (next: Task) => {
		const writeAccess = next.write_access ?? task?.write_access;
		// Keep what's being typed; take everything else from the server.
		if (!task || title === task.title) title = next.title;
		if (!task || description === (task.description ?? '')) {
			description = next.description ?? '';
			descriptionStart = descriptionSource(next);
		}
		task = { ...next, write_access: writeAccess };
	};
	$: if (id) void load();

	const update = async (changes: TaskChanges) => {
		if (!task) return;
		const previous = task;
		task = { ...task, ...changes };
		const next = await updateTaskById(getAccessToken(), previous.id, changes).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		setTask(next ?? previous);
		if (next) void refreshSide();
	};

	const saveTitle = () => {
		const value = title.trim();
		if (!task || value === task.title) return;
		if (!value) title = task.title;
		else void update({ title: value });
	};
	const saveDescription = () => {
		if (!task || description === (task.description ?? '')) return;
		const md = description.trim() ? description : null;
		void update({
			description: md,
			data: { ...task.data, description: md && descriptionCopy ? { ...descriptionCopy, md } : null }
		});
	};

	const remove = async () => {
		if (!task) return;
		const folderId = task.folder_id;
		const ok = await deleteTaskById(getAccessToken(), task.id).catch((error) => {
			toast.error(`${error}`);
			return false;
		});
		if (ok) await goto(`/folders/${folderId}`);
	};

	const newChat = async () => {
		if (!task) return;
		const { folder_id: folderId, id: taskId } = task;
		const prompt = [`#${task.number} ${task.title}`, task.description ?? '']
			.filter(Boolean)
			.join('\n\n');
		if ($selectedFolder?.id !== folderId) await goto(`/folders/${folderId}`);
		if ($page.params.folderId === folderId || $selectedFolder?.id === folderId)
			chatTabRequest.set({ folderId, draft: { prompt, taskId } });
	};

	const onEvent = (event: { data?: { type?: string; data?: any } }) => {
		const type = event?.data?.type;
		if (type === 'task:changed' && event.data!.data.task.id === id) {
			setTask(event.data!.data.task);
			void refreshSide();
		} else if (type === 'task:deleted' && event.data!.data.id === id) missing = true;
	};
	onMount(() => $socket?.on('events', onEvent));
	onDestroy(() => $socket?.off('events', onEvent));

	// s, p and a open the pickers, as on a list row, unless you're typing.
	const keys = (event: KeyboardEvent) => {
		if ($settings?.keyboardShortcuts === false) return;
		if (!$active || !task?.write_access) return;
		if (event.metaKey || event.ctrlKey || event.altKey || event.isComposing) return;
		const target = event.target as HTMLElement;
		if (target.closest('input, textarea, [contenteditable="true"], [role="menu"], [role="dialog"]'))
			return;
		const kind = ({ s: 'status', p: 'priority', a: 'assignee' } as const)[event.key];
		if (kind) {
			event.preventDefault();
			picker = kind;
		} else if (event.key === 'i' && $user && task.assignee_id !== $user.id) {
			event.preventDefault();
			void update({ assignee_id: $user.id });
		}
	};

	$: statuses = taskStatuses(task?.folder?.statuses, (key) => $i18n.t(key));
	// The status's name now if it still exists, so default statuses are translated; else its name then.
	$: statusName = (id: string | null, name: string | null) =>
		statuses.find((item) => item.id === id)?.name ?? name ?? id ?? '';
	$: priorityName = (priority: unknown) =>
		priorityDefs((key) => $i18n.t(key)).find((item) => item.id === priorityKey(String(priority)))
			?.name ?? '';

	// One line per change, in the words Linear uses.
	const describe = (entry: TaskHistoryEntry): string => {
		const to = entry.new_value;
		if (entry.field === 'status')
			return $i18n.t('changed status from {{from}} to {{to}}', {
				from: statusName(entry.old_value, entry.old_name),
				to: statusName(entry.new_value, entry.new_name)
			});
		if (entry.field === 'priority')
			return to
				? $i18n.t('set priority to {{priority}}', { priority: priorityName(to) })
				: $i18n.t('removed the priority');
		if (entry.field === 'assignee_id')
			return to
				? $i18n.t('assigned to {{name}}', { name: entry.new_name ?? '' })
				: $i18n.t('removed the assignee');
		if (entry.field === 'due_date')
			return to
				? $i18n.t('set the due date to {{date}}', { date: formatDue(to) })
				: $i18n.t('removed the due date');
		if (entry.field === 'title') return $i18n.t('renamed to {{title}}', { title: to ?? '' });
		if (entry.field === 'folder_id')
			return entry.new_name
				? $i18n.t('moved to {{folder}}', { folder: entry.new_name })
				: $i18n.t('moved to another folder');
		return '';
	};

	const railLabel = 'mb-1 text-[0.6875rem] text-base-400 dark:text-base-500';
	const groupLabel = 'mb-1.5 text-xs text-base-400 dark:text-base-500';
</script>

<svelte:window on:keydown={keys} />

{#if task}
	<!-- LICENSE covers this Open WebUI browser-title identifier.
		Do not alter, remove, obscure, or replace it except as LICENSE permits:
		https://docs.openwebui.com/license. -->
	<PageTitle title={`#${task.number} ${task.title} / ${$WEBUI_NAME}`} />
{/if}

{#if missing}
	<div class="p-6 text-sm text-base-500 dark:text-base-400">
		{$i18n.t('This task was deleted, or you no longer have access to it.')}
	</div>
{:else if !task}
	<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
{:else}
	{@const editable = !!task.write_access}
	<!-- Full width with the folder Overview's margins, so the rail sits at the right edge. -->
	<div class="w-full px-2.5 pt-0.5 pb-16 @container md:px-3.5">
		<!-- Columns follow the space the page has, not the window: tabs and splits can be narrow. -->
		<div class="grid w-full gap-7 @2xl:grid-cols-[minmax(0,1fr)_16rem]">
			<div class="min-w-0">
				<div class="flex items-center gap-1 text-xs text-base-400 dark:text-base-500">
					<a
						href={`/folders/${task.folder_id}`}
						class="truncate transition-colors hover:text-base-700 dark:hover:text-base-200"
						>{task.folder?.name ?? ''}</a
					>
					<span aria-hidden="true">›</span>
					<span class="tabular-nums">#{task.number}</span>
					{#if editable}
						<Dropdown align="start">
							<button
								type="button"
								class="ms-1 flex size-6 items-center justify-center rounded-lg text-base-400 transition-colors hover:text-base-700 dark:text-base-500 dark:hover:text-base-300"
								aria-label={$i18n.t('More')}
							>
								<MoreHorizontal className="size-3.5" />
							</button>
							<DropdownMenu slot="content" className="w-40">
								<button
									type="button"
									on:click={() => {
										navigator.clipboard.writeText(`${location.origin}/tasks/${task?.id}`);
										toast.success($i18n.t('Copied link to clipboard'));
									}}
								>
									<FileNavIcon name="copy" class="size-3.5" />{$i18n.t('Copy link')}
								</button>
								{#if $user?.role === 'admin' || task.user_id === $user?.id || task.folder?.user_id === $user?.id}
									<button type="button" on:click={() => (showDelete = true)}>
										<FileNavIcon name="trash" class="size-3.5" />{$i18n.t('Delete')}
									</button>
								{/if}
							</DropdownMenu>
						</Dropdown>
					{/if}
				</div>

				{#if editable}
					<input
						class="mt-2 w-full bg-transparent text-xl font-medium text-base-900 outline-hidden dark:text-base-0"
						aria-label={$i18n.t('Task title')}
						bind:value={title}
						on:blur={saveTitle}
						on:keydown={(event) => {
							if (event.key === 'Enter') (event.currentTarget as HTMLInputElement).blur();
						}}
					/>
					<div class="mt-3" on:focusout={saveDescription}>
						<RichTextInput
							id="task-description"
							className="input-prose min-h-[60px] text-[0.8125rem]! leading-relaxed! text-base-700 dark:text-base-200"
							placeholder={$i18n.t('Add description…')}
							autofocus={false}
							json={true}
							value={descriptionStart as string}
							onChange={(content) => {
								description = content.md;
								descriptionCopy = { json: content.json, html: content.html };
							}}
						/>
					</div>
				{:else}
					<h2 class="mt-2 text-xl font-medium text-base-900 dark:text-base-0">{task.title}</h2>
					{#if task.description}
						<div
							class="markdown-prose mt-3 text-[0.8125rem] leading-relaxed text-base-700 dark:text-base-200"
						>
							<Markdown
								id={`task-description-${task.id}`}
								content={task.description}
								allowEmbeds={false}
								allowHtml={false}
								editCodeBlock={false}
							/>
						</div>
					{/if}
				{/if}

				<!-- Chats started from this task, with whether a reply is still running or waiting. -->
				<section class="mt-8">
					<div class="flex items-center justify-between">
						<h3 class={groupLabel}>{$i18n.t('Chats')}</h3>
						{#if editable}
							<button
								type="button"
								class="flex h-6 items-center gap-1 rounded-lg px-1 text-xs text-base-500 transition-colors hover:text-base-800 dark:text-base-400 dark:hover:text-base-100"
								on:click={newChat}
							>
								<Plus className="size-3.5" />{$i18n.t('New Chat')}
							</button>
						{/if}
					</div>
					{#if chats.length}
						<ul class="flex flex-col">
							{#each chats as chat (chat.id)}
								<li>
									<a
										href={`/c/${chat.id}`}
										class="-mx-2 flex min-h-8 items-center gap-2 rounded-xl px-2 py-1.5 text-[0.8125rem] text-base-800 transition-colors hover:text-base-1000 dark:text-base-200 dark:hover:text-base-0"
									>
										<span class="flex size-4 shrink-0 items-center justify-center">
											{#if chat.pending_approval}
												<span
													class="size-1.5 rounded-full bg-yellow-500"
													role="status"
													aria-label={$i18n.t('Waiting for approval')}
													title={$i18n.t('Waiting for approval')}
												></span>
											{:else if chat.active}
												<span role="status" aria-label={$i18n.t('Generating…')}
													><Spinner className="size-3" /></span
												>
											{:else}
												<FileNavIcon name="chat-lines" class="size-3.5" />
											{/if}
										</span>
										<span class="min-w-0 flex-1 truncate">{chat.title}</span>
										<span class="shrink-0 text-[0.6875rem] text-base-400 dark:text-base-500"
											>{chat.owner_name ?? ''} · {dayjs(chat.updated_at * 1000).fromNow()}</span
										>
									</a>
								</li>
							{/each}
						</ul>
					{:else}
						<p class="text-xs text-base-400 dark:text-base-500">
							{$i18n.t('Start a chat to work on this task with a model or an agent.')}
						</p>
					{/if}
				</section>

				<section class="mt-8">
					<h3 class={groupLabel}>{$i18n.t('Activity')}</h3>
					<ul class="flex flex-col gap-1.5 text-xs text-base-500 dark:text-base-400">
						<li>
							<span class="text-base-700 dark:text-base-200">{task.user?.name ?? ''}</span>
							{$i18n.t('created the task')} · {dayjs(task.created_at * 1000).fromNow()}
						</li>
						{#each history as entry (entry.id)}
							{@const line = describe(entry)}
							{#if line}
								<li>
									<span class="text-base-700 dark:text-base-200">{entry.user?.name ?? ''}</span>
									{line} · {dayjs(entry.created_at * 1000).fromNow()}
								</li>
							{/if}
						{/each}
					</ul>
					<!-- Sets the comments apart from the activity above. -->
					<hr class="mt-8 mb-4 border-base-50/80 dark:border-base-850/50" />
					{#key task.id}
						<CommentsPanel embedded inline view={{ resource_type: 'task', resource_id: task.id }} />
					{/key}
				</section>
			</div>

			<aside class="flex flex-col gap-4 text-base-700 dark:text-base-200">
				<div>
					<div class={railLabel}>{$i18n.t('Status')}</div>
					<TaskStatus
						{task}
						labeled
						disabled={!editable}
						show={picker === 'status'}
						onChange={(status) => void update({ status })}
						onManage={editable ? () => (showStatuses = true) : null}
					/>
				</div>
				<div>
					<div class={railLabel}>{$i18n.t('Priority')}</div>
					<TaskPriority
						{task}
						labeled
						disabled={!editable}
						show={picker === 'priority'}
						onChange={(priority) => void update({ priority })}
					/>
				</div>
				<div>
					<div class={railLabel}>{$i18n.t('Assignee')}</div>
					<TaskAssignee
						folderId={task.folder_id}
						assignee={task.assignee}
						labeled
						disabled={!editable}
						show={picker === 'assignee'}
						onChange={(person) => {
							if (task) task = { ...task, assignee: person };
							void update({ assignee_id: person?.id ?? null });
						}}
					/>
				</div>
				<div>
					<div class={railLabel}>{$i18n.t('Due date')}</div>
					<TaskDueDate
						date={task.due_date}
						overdue={isOverdue(task)}
						labeled
						disabled={!editable}
						onChange={(due_date) => void update({ due_date })}
					/>
				</div>
				<div>
					<div class={railLabel}>{$i18n.t('Tags')}</div>
					<FolderTags
						resourceType="tasks"
						chat={task}
						folderId={task.folder_id}
						{editable}
						max={6}
						alwaysShowAdd
						align="start"
					/>
				</div>
				<div>
					<div class={railLabel}>{$i18n.t('Folder')}</div>
					<TaskFolder
						folder={task.folder}
						disabled={!editable ||
							(task.user_id !== $user?.id && task.folder?.user_id !== $user?.id)}
						onChange={(next) => void update({ folder_id: next.id })}
					/>
				</div>
				<div class="text-[0.6875rem] leading-5 text-base-400 dark:text-base-500">
					<div>{$i18n.t('Created by {{name}}', { name: task.user?.name ?? '' })}</div>
					<div>{dayjs(task.created_at * 1000).format('LL')}</div>
				</div>
			</aside>
		</div>
	</div>

	<ConfirmDialog bind:show={showDelete} title={$i18n.t('Delete task?')} onConfirm={remove}>
		<div class="flex-1 text-sm text-base-700 line-clamp-3 dark:text-base-300">
			{$i18n.t('This deletes #{{number}} with its history and comments. Its chats stay.', {
				number: task.number
			})}
		</div>
	</ConfirmDialog>
	<!-- Writing a task needs write access to its folder, which is what editing its statuses needs. -->
	<TaskStatusesModal
		bind:show={showStatuses}
		folderId={task.folder_id}
		statuses={task.folder?.statuses ?? []}
		onSaved={() => void load()}
	/>
{/if}
