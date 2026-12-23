<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onDestroy } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	const i18n = getContext<Writable<i18nType>>('i18n');

	import dayjs from 'dayjs';
	import relativeTime from 'dayjs/plugin/relativeTime';
	import localizedFormat from 'dayjs/plugin/localizedFormat';
	dayjs.extend(relativeTime);
	dayjs.extend(localizedFormat);

	import { getUsers } from '$lib/apis/users';
	import { toast } from 'svelte-sonner';

	import { addUserToGroup, removeUserFromGroup } from '$lib/apis/groups';
	import { WEBUI_API_BASE_URL } from '$lib/constants';
	import { settings } from '$lib/stores';

	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import Search from '$lib/components/icons/Search.svelte';
	import Pagination from '$lib/components/common/Pagination.svelte';
	import DocumentArrowUp from '$lib/components/icons/DocumentArrowUp.svelte';
	import Download from '$lib/components/icons/Download.svelte';
	import EllipsisHorizontal from '$lib/components/icons/EllipsisHorizontal.svelte';
	import ChevronDown from '$lib/components/icons/ChevronDown.svelte';
	import ChevronUp from '$lib/components/icons/ChevronUp.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import { parseCsv } from '$lib/utils';
	import { withListFocus } from '$lib/utils/listFocus';
	import { announce } from '$lib/utils/announce';

	type GroupUser = {
		id: string;
		name: string;
		email: string;
		role: string;
		last_active_at: number;
		group_ids?: string[];
		archived_at?: number | null;
	};

	type CsvImportRow = {
		idx: number;
		email: string;
	};

	type CsvParseResult = {
		validRows: CsvImportRow[];
		invalidRows: number[];
	};

	type GroupMemberUpdate = {
		member_count?: number;
	};

	const BATCH_SIZE = 10;

	const isPresent = <T,>(value: T | null | undefined): value is T => value != null;

	const chunk = <T,>(items: T[], size: number) =>
		Array.from({ length: Math.ceil(items.length / size) }, (_, idx) =>
			items.slice(idx * size, idx * size + size)
		);

	const unique = <T,>(items: T[]) => [...new Set(items)];

	const parseCsvRows = (csv: string): CsvParseResult =>
		parseCsv(csv, ',')
			.slice(1)
			.map((row, index) => ({ row, idx: index + 1 }))
			.reduce<CsvParseResult>(
				(acc, { row, idx }) => {
					const columns = row.map((col) => col.trim());
					const isBlank = columns.length === 1 && columns[0] === '';
					const email = columns[1]?.toLowerCase();

					if (isBlank) return acc;
					if (columns.length !== 2 || !email) {
						return { ...acc, invalidRows: [...acc.invalidRows, idx] };
					}

					return { ...acc, validRows: [...acc.validRows, { idx, email }] };
				},
				{ validRows: [], invalidRows: [] }
			);

	export let groupId: string;
	export let userCount = 0;
	export let onMemberChange: Function = () => {};
	// '' lists every user, 'members' only this group's, 'inherited' switches to InheritedMembers.
	export let membership = '';
	let roleFilter = '';

	let users: GroupUser[] | null = null;
	let listElement: HTMLElement;
	let total: number | null = null;

	let query = '';
	let searchDebounceTimer: ReturnType<typeof setTimeout>;
	let inputFiles: FileList | null = null;
	let fileInputElement: HTMLInputElement;
	// $i18n.t('Importing...')
	let importing = false;
	let orderBy = groupId ? `group_id:${groupId}` : 'last_active_at'; // default sort key
	let direction = 'desc'; // default sort order

	let page = 1;

	const sortOrderId = `sort-order-${uuidv4()}`;

	const setSortKey = (key: string) => {
		if (orderBy === key) {
			direction = direction === 'asc' ? 'desc' : 'asc';
		} else {
			orderBy = key;
			direction = key === 'last_active_at' ? 'desc' : 'asc';
		}
		page = 1;
		announce(direction === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending'));
	};

	// The user list's role badge colours.
	$: roleClass = (role: string) => {
		if (role === 'admin') {
			return ($settings?.highContrastMode ?? false)
				? 'text-[#434eb8] bg-[#5e6ad2]/[0.18] dark:text-[#919eff]'
				: 'text-[#5e6ad2] bg-[#5e6ad2]/[0.18] dark:text-[#919eff]';
		}
		if (role === 'user') {
			return ($settings?.highContrastMode ?? false)
				? 'text-emerald-800 bg-emerald-500/[0.18] dark:text-emerald-400'
				: 'text-emerald-600 bg-emerald-500/[0.18] dark:text-emerald-400';
		}
		return 'text-base-400 bg-base-500/5 dark:text-base-600';
	};

	const getUserList = async () => {
		try {
			const res = await getUsers(
				getAccessToken(),
				query,
				orderBy,
				direction,
				roleFilter,
				membership === 'members' ? groupId : '',
				page,
				undefined,
				membership === 'members' ? null : false
			).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (res) {
				users = res.users;
				total = res.total;
			}
		} catch (err) {
			console.error(err);
		}
	};

	const toggleMember = async (userId: string, state: string) => {
		let res = null;

		if (state === 'checked') {
			res = await addUserToGroup(getAccessToken(), groupId, [userId]).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
		} else {
			res = await removeUserFromGroup(getAccessToken(), groupId, [userId]).catch((error) => {
				toast.error(`${error}`);
				return null;
			});
		}

		if (res) {
			userCount = res.member_count ?? userCount;
			onMemberChange(res);
		}

		await getUserList();
	};

	const clearFileInput = () => {
		inputFiles = null;
		if (fileInputElement) {
			fileInputElement.value = '';
		}
	};

	const getExactUserIdByEmail = async ({ idx, email }: CsvImportRow) =>
		getUsers(getAccessToken(), email)
			.then((res) => {
				const user = ((res?.users ?? []) as { id?: string; email?: string }[]).find(
					(u) => u.email?.toLowerCase() === email
				);

				if (user?.id) return user.id;

				toast.error(`Row ${idx + 1}: ${$i18n.t('User not found.')}`);
				return null;
			})
			.catch((error) => {
				toast.error(`Row ${idx + 1}: ${error}`);
				return null;
			});

	const resolveUserIds = async (rows: CsvImportRow[]) => {
		const resolvedUserIds: (string | null)[] = [];

		for (const rowsBatch of chunk(rows, BATCH_SIZE)) {
			resolvedUserIds.push(...(await Promise.all(rowsBatch.map(getExactUserIdByEmail))));
		}

		return unique(resolvedUserIds.filter(isPresent));
	};

	const addUserIdToCurrentGroup = async (userId: string) =>
		addUserToGroup(getAccessToken(), groupId, [userId]).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

	const addUserIdsToCurrentGroup = (userIds: string[]) =>
		userIds.reduce<Promise<GroupMemberUpdate | null>>(async (lastGroupPromise, userId) => {
			const lastGroup = await lastGroupPromise;
			const group = await addUserIdToCurrentGroup(userId);

			if (!group) return lastGroup;

			userCount = group.member_count ?? userCount;
			return group;
		}, Promise.resolve(null));

	const importCsv = async (file: File) => {
		if (!groupId || importing) return;

		importing = true;

		try {
			const { validRows, invalidRows } = parseCsvRows(await file.text());
			const initialCount = userCount;
			invalidRows.forEach((idx) => toast.error(`Row ${idx + 1}: ${$i18n.t('Invalid format.')}`));

			const lastGroup = await addUserIdsToCurrentGroup(await resolveUserIds(validRows));

			if (lastGroup) {
				onMemberChange(lastGroup);
			}

			const importedCount = Math.max(0, userCount - initialCount);
			if (importedCount > 0) {
				toast.success(
					$i18n.t('Successfully imported {{userCount}} users.', { userCount: importedCount })
				);
			}

			await getUserList();
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			clearFileInput();
			importing = false;
		}
	};

	const handleFileChange = async () => {
		const file = inputFiles?.[0];
		if (!file) return;

		await importCsv(file);
	};

	const downloadCsvTemplate = () => {
		const url = URL.createObjectURL(new Blob(['Name,Email\n'], { type: 'text/csv;charset=utf-8' }));
		const a = document.createElement('a');
		a.href = url;
		a.download = 'group-import.csv';
		a.click();
		URL.revokeObjectURL(url);
	};

	$: if (
		page !== null &&
		orderBy !== null &&
		direction !== null &&
		roleFilter !== null &&
		membership !== null
	) {
		getUserList();
	}

	const handleSearchInput = () => {
		clearTimeout(searchDebounceTimer);
		searchDebounceTimer = setTimeout(() => {
			if (page !== 1) {
				page = 1;
			} else {
				getUserList();
			}
		}, 300);
	};

	onDestroy(() => {
		clearTimeout(searchDebounceTimer);
	});
</script>

<!-- A column label that sorts, in the team Members tab's muted column-label style. -->
{#snippet sortLabel(key: string, label: string, className: string)}
	<button
		type="button"
		class="flex items-center gap-1 transition hover:text-base-600 dark:hover:text-base-400 {className}"
		on:click={() => setSortKey(key)}
		aria-describedby={orderBy === key ? sortOrderId : undefined}
	>
		<span class="truncate">{label}</span>
		{#if orderBy === key}
			{#if direction === 'asc'}<ChevronUp className="size-2.5 shrink-0" strokeWidth="2.5" />
			{:else}<ChevronDown className="size-2.5 shrink-0" strokeWidth="2.5" />{/if}
			<span id={sortOrderId} hidden
				>{direction === 'asc' ? $i18n.t('Ascending') : $i18n.t('Descending')}</span
			>
		{/if}
	</button>
{/snippet}

<div bind:this={listElement} class="flex h-full min-h-0 w-full flex-col">
	<input
		bind:this={fileInputElement}
		hidden
		bind:files={inputFiles}
		type="file"
		accept=".csv"
		disabled={importing}
		on:change={handleFileChange}
	/>

	<!-- The team Members tab's toolbar: search on the left, Import and the Direct/Inherited filter on the right. -->
	<div class="flex h-8 w-full shrink-0 items-center gap-2">
		<div class="flex min-w-0 flex-1 items-center">
			<div class="me-3 ms-1 self-center"><Search className="size-3.5" /></div>
			<div class="sr-only" aria-live="polite" aria-atomic="true">
				{#if query && total !== null}
					{total === 0
						? $i18n.t('No users were found.')
						: total === 1
							? $i18n.t('1 item')
							: $i18n.t('{{count}} items', { count: total })}
				{/if}
			</div>
			<input
				class="w-full rounded-e-xl bg-transparent py-1 text-sm outline-hidden"
				data-focus-fallback
				bind:value={query}
				on:input={handleSearchInput}
				aria-label={$i18n.t('Search')}
				placeholder={$i18n.t('Search')}
			/>
		</div>

		<!-- The admin user list's FilterMenu, then admin Models' ⋯ Actions menu. -->
		<div class="flex shrink-0 items-center gap-1">
			<FilterMenu
				sections={[
					{
						label: $i18n.t('Members'),
						value: membership,
						items: [
							{ value: 'members', label: $i18n.t('Members') },
							{ value: 'inherited', label: $i18n.t('Inherited') }
						],
						onChange: (value) => {
							membership = value;
							page = 1;
						}
					},
					{
						label: $i18n.t('Role'),
						value: roleFilter,
						items: [
							{ value: 'admin', label: $i18n.t('Admin') },
							{ value: 'user', label: $i18n.t('User') },
							{ value: 'pending', label: $i18n.t('Pending') }
						],
						onChange: (value) => {
							roleFilter = value;
							page = 1;
						}
					},
					{
						label: $i18n.t('Sort'),
						value: orderBy === `group_id:${groupId}` ? '' : orderBy,
						items: [
							{ value: 'name', label: $i18n.t('Name') },
							{ value: 'email', label: $i18n.t('Email') },
							{ value: 'role', label: $i18n.t('Role') },
							{ value: 'last_active_at', label: $i18n.t('Last Active') }
						],
						onChange: (value) => {
							orderBy = value || `group_id:${groupId}`;
							direction = value === 'last_active_at' || !value ? 'desc' : 'asc';
							page = 1;
						}
					}
				]}
			/>

			<Dropdown closeOnSelect align="end">
				<button
					type="button"
					class="relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0"
					aria-label={$i18n.t('Actions')}
					title={$i18n.t('Actions')}
				>
					{#if importing}<Spinner className="size-3" />
					{:else}<EllipsisHorizontal className="size-3.5" />{/if}
				</button>

				<div slot="content">
					<DropdownMenu className="min-w-[10.625rem] shadow-sm">
						<button
							class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100 disabled:pointer-events-none disabled:opacity-40"
							type="button"
							disabled={importing || !groupId}
							on:click={() => fileInputElement?.click()}
						>
							<DocumentArrowUp className="size-3.5" />
							<div class="flex items-center">{$i18n.t('Import CSV')}</div>
						</button>

						<button
							class="flex h-[1.6875rem] w-full cursor-pointer select-none items-center gap-2 rounded-xl bg-transparent px-2 text-[0.8125rem] hover:text-base-900 dark:hover:text-base-100"
							type="button"
							on:click={downloadCsvTemplate}
						>
							<Download className="size-3.5" />
							<div class="flex items-center">{$i18n.t('Download CSV Template')}</div>
						</button>

						<div class="px-2 py-0.5 text-[0.625rem] leading-3 text-base-400 dark:text-base-500">
							{$i18n.t('CSV: Name,Email')}
						</div>
					</DropdownMenu>
				</div>
			</Dropdown>
		</div>
	</div>

	{#if users === null || total === null}
		<div class="my-10 flex justify-center"><Spinner className="size-4" /></div>
	{:else if users.length > 0}
		<!-- $i18n.t('MBR') -->
		<!-- The team Members tab's column labels and rows. -->
		<div
			class="flex w-full shrink-0 items-center gap-2 px-2 pb-2 text-xs text-base-400 dark:text-base-600"
		>
			<div class="w-4 shrink-0"></div>
			{@render sortLabel('name', $i18n.t('Name'), 'min-w-0 flex-1')}
			{@render sortLabel('role', $i18n.t('Role'), 'w-14 shrink-0')}
			{@render sortLabel('last_active_at', $i18n.t('Last Active'), 'w-20 shrink-0')}
		</div>
		<div class="min-h-0 flex-1 overflow-y-auto">
			<ul class="flex flex-col" aria-label={$i18n.t('Users')}>
				{#each users as user, userIdx (user?.id ?? userIdx)}
					<li class="group flex min-h-7 w-full items-center gap-2 rounded-xl px-2 py-1">
						<!-- A member's tick always shows; the empty box only on hover or focus. -->
						<div
							class="flex w-4 shrink-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 {(
								user?.group_ids ?? []
							).includes(groupId)
								? ''
								: 'opacity-0'}"
						>
							<Checkbox
								ariaLabel={user.name}
								data-focus-row={user.id}
								state={(user?.group_ids ?? []).includes(groupId) ? 'checked' : 'unchecked'}
								on:change={(e) => {
									withListFocus(listElement, user.id, () => toggleMember(user.id, e.detail));
								}}
							/>
						</div>
						<div class="flex min-w-0 flex-1 items-center gap-2">
							<img
								class="size-5 shrink-0 rounded-full object-cover"
								src={`${WEBUI_API_BASE_URL}/users/${user.id}/profile/image`}
								alt=""
							/>
							<span
								class="min-w-0 shrink truncate text-[0.8125rem] leading-5 text-base-800 dark:text-base-200"
								>{user.name}</span
							>
							{#if user.archived_at}
								<span class="shrink-0 text-[0.6875rem] leading-5 text-base-500 dark:text-base-400"
									>{$i18n.t('Archived')}</span
								>
							{/if}
							<span
								class="min-w-0 flex-1 truncate text-[0.6875rem] leading-5 text-base-400 dark:text-base-500"
								>{user.email}</span
							>
						</div>
						<div class="w-14 shrink-0">
							<span
								class="-ms-1.25 inline-flex items-center rounded-xs px-1.25 py-px text-xs leading-4 font-normal capitalize {roleClass(
									user.role
								)}">{$i18n.t(user.role)}</span
							>
						</div>
						<div class="w-20 shrink-0 truncate text-[0.6875rem] text-base-400 dark:text-base-500">
							<Tooltip
								content={new Date(user.last_active_at * 1000).toLocaleString($i18n.language, {
									dateStyle: 'medium',
									timeStyle: 'long'
								})}
							>
								{dayjs(user.last_active_at * 1000)
									.locale($i18n.language)
									.fromNow()}
							</Tooltip>
						</div>
					</li>
				{/each}
			</ul>
		</div>

		{#if total > 30}
			<div class="shrink-0">
				<Pagination bind:page count={total} perPage={30} />
			</div>
		{/if}
	{:else}
		<div class="py-10 text-center text-xs text-base-500">
			{$i18n.t('No users were found.')}
		</div>
	{/if}
</div>
