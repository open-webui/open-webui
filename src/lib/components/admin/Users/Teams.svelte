<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, onMount } from 'svelte';
	import dayjs from 'dayjs';
	import { goto } from '$app/navigation';
	import { toast } from 'svelte-sonner';

	import { getAllTeams, type Team } from '$lib/apis/teams';

	import TeamIcon from '$lib/components/teams/TeamIcon.svelte';
	import TeamModal from '$lib/components/teams/TeamModal.svelte';
	import FileNavIcon from '$lib/components/chat/FileNav/Icon.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import DropdownSub from '$lib/components/common/DropdownSub.svelte';
	import FilterMenu from '$lib/components/workspace/common/FilterMenu.svelte';
	import AdjustmentsHorizontal from '$lib/components/icons/AdjustmentsHorizontal.svelte';
	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';
	import Check from '$lib/components/icons/Check.svelte';
	import Plus from '$lib/components/icons/Plus.svelte';
	import SponsorNotice from './SponsorNotice.svelte';

	const i18n = getContext<any>('i18n');

	// Every team, laid out like the admin Groups page: search, then the tree with its guides.
	let teams: Team[] | null = null;
	let query = '';
	let searchInput: HTMLInputElement;
	let editing: Team | null = null;
	let showEdit = false;

	const load = async () => {
		teams = await getAllTeams(getAccessToken()).catch((error) => {
			toast.error(`${error}`);
			return [];
		});
	};
	onMount(load);

	// The Groups page's toolbar: filters, ordering (a personal preference) and the round +.
	let sortKey: 'name' | 'members' = localStorage?.teamSortKey === 'members' ? 'members' : 'name';
	let sortDirection: 'asc' | 'desc' =
		localStorage?.teamSortDirection === 'asc' || localStorage?.teamSortDirection === 'desc'
			? localStorage.teamSortDirection
			: sortKey === 'members'
				? 'desc'
				: 'asc';
	$: if (teams) {
		localStorage.teamSortKey = sortKey;
		localStorage.teamSortDirection = sortDirection;
	}
	let filters = { access: '', members: '', parent: '' };
	const setFilter = (key: keyof typeof filters) => (value: string) =>
		(filters = { ...filters, [key]: value });
	$: searching = !!query.trim() || Object.values(filters).some(Boolean);
	let showCreate = false;

	$: byId = new Map((teams ?? []).map((team) => [team.id, team]));
	const parentOf = (team: Team) =>
		team.parent_id && byId.has(team.parent_id) ? team.parent_id : null;
	const ancestorIds = (team: Team) => {
		const ids: string[] = [];
		for (let id = parentOf(team); id && !ids.includes(id); id = parentOf(byId.get(id)!))
			ids.push(id);
		return ids;
	};
	$: matches = (team: Team) =>
		team.name.toLowerCase().includes(query.trim().toLowerCase()) &&
		(!filters.access || (team.is_private ? 'private' : 'public') === filters.access) &&
		(!filters.members || ((team.member_count ?? 0) > 0 ? 'some' : 'empty') === filters.members) &&
		(!filters.parent ||
			(filters.parent === 'none' ? !parentOf(team) : ancestorIds(team).includes(filters.parent)));

	// Active teams first, then archived ones; in each, parents before their
	// sub-teams, siblings in the chosen order, and a match keeps its parents, as on Groups.
	$: treeRows = (list: Team[]) => {
		const inList = new Set(list.map((team) => team.id));
		const parentIn = (team: Team) => {
			const parent = parentOf(team);
			return parent && inList.has(parent) && !ancestorIds(team).includes(team.id) ? parent : null;
		};
		const children = new Map<string | null, Team[]>();
		for (const team of list)
			children.set(parentIn(team), [...(children.get(parentIn(team)) ?? []), team]);
		const direction = sortDirection === 'asc' ? 1 : -1;
		for (const siblings of children.values())
			siblings.sort(
				(a, b) =>
					direction *
					(sortKey === 'members'
						? (a.member_count ?? 0) - (b.member_count ?? 0) || a.name.localeCompare(b.name)
						: a.name.localeCompare(b.name))
			);
		const shown = new Set<string>();
		for (const team of list)
			if (!searching || matches(team))
				for (const id of [team.id, ...ancestorIds(team)]) if (inList.has(id)) shown.add(id);
		const out: { team: Team; depth: number }[] = [];
		const walk = (parentId: string | null, depth: number) => {
			for (const team of children.get(parentId) ?? []) {
				if (!shown.has(team.id)) continue;
				out.push({ team, depth });
				walk(team.id, depth + 1);
			}
		};
		walk(null, 0);
		return out;
	};
	$: sections = [
		{ label: $i18n.t('Active'), rows: treeRows((teams ?? []).filter((team) => !team.archived_at)) },
		{
			label: $i18n.t('Archived'),
			rows: treeRows((teams ?? []).filter((team) => !!team.archived_at))
		}
	].filter((section) => section.rows.length);
	$: parents = (teams ?? []).filter((team) =>
		(teams ?? []).some((child) => parentOf(child) === team.id)
	);

	const iconButton =
		'relative flex size-6.5 shrink-0 items-center justify-center rounded-full border border-base-100 bg-base-50/60 text-base-500 transition-colors hover:bg-base-100 hover:text-base-900 aria-expanded:bg-base-100 aria-expanded:text-base-900 dark:border-base-850 dark:bg-base-850/50 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0 dark:aria-expanded:bg-base-850 dark:aria-expanded:text-base-0';

	// Archived teams can't be edited; their page is where they're unarchived.
	const open = (team: Team) => {
		if (team.archived_at) return goto(`/teams/${team.id}`);
		editing = team;
		showEdit = true;
	};
</script>

{#if editing}
	<TeamModal bind:show={showEdit} team={editing} onSaved={load} />
{/if}
<TeamModal bind:show={showCreate} onSaved={load} />

{#if teams === null}
	<div class="flex justify-center py-16"><Spinner className="size-4" /></div>
{:else}
	<div>
		<div class="sticky top-0 z-10 bg-base-0 dark:bg-base-900">
			<div class="flex h-8 items-center gap-1">
				<div class="sr-only" aria-live="polite" aria-atomic="true">
					{#if searching && teams !== null}
						{teams.filter(matches).length === 0
							? $i18n.t('No teams found')
							: teams.filter(matches).length === 1
								? $i18n.t('1 item')
								: $i18n.t('{{count}} items', { count: teams.filter(matches).length })}
					{/if}
				</div>
				<label
					class="flex h-full min-w-0 flex-1 items-center gap-2 px-1 text-base-400 dark:text-base-500"
				>
					<FileNavIcon name="search" class="size-3.5 shrink-0" />
					<input
						class="min-w-0 flex-1 bg-transparent text-[0.8125rem] text-base-800 outline-hidden placeholder:text-base-400 dark:text-base-100 dark:placeholder:text-base-500"
						bind:this={searchInput}
						bind:value={query}
						on:keydown={(event) => {
							if (event.isComposing || event.keyCode === 229) return;
							if (event.key !== 'Escape') return;
							if (query) query = '';
							else searchInput.blur();
						}}
						aria-label={$i18n.t('Search Teams')}
						placeholder={$i18n.t('Search Teams')}
					/>
					{#if query}
						<button
							type="button"
							class="flex size-4 shrink-0 items-center justify-center rounded-full hover:text-base-700 dark:hover:text-base-200"
							aria-label={$i18n.t('Clear search')}
							on:click={() => {
								query = '';
								searchInput?.focus();
							}}
						>
							<XMark className="size-3" strokeWidth="2" />
						</button>
					{/if}
				</label>

				<div class="flex shrink-0 items-center gap-1">
					<FilterMenu
						sections={[
							{
								label: $i18n.t('Access'),
								value: filters.access,
								items: [
									{ value: 'public', label: $i18n.t('Public') },
									{ value: 'private', label: $i18n.t('Private') }
								],
								onChange: setFilter('access')
							},
							{
								label: $i18n.t('Members'),
								value: filters.members,
								items: [
									{ value: 'some', label: $i18n.t('Has members') },
									{ value: 'empty', label: $i18n.t('Empty') }
								],
								onChange: setFilter('members')
							},
							...(parents.length
								? [
										{
											label: $i18n.t('Parent team'),
											value: filters.parent,
											items: [
												{ value: 'none', label: $i18n.t('None') },
												...parents.map((team) => ({ value: team.id, label: team.name }))
											],
											onChange: setFilter('parent')
										}
									]
								: [])
						]}
					/>

					<Dropdown align="end">
						<button
							type="button"
							class={iconButton}
							aria-label={$i18n.t('Display options')}
							title={$i18n.t('Display options')}
						>
							<AdjustmentsHorizontal className="size-3.75" />
						</button>

						<DropdownMenu slot="content" className="w-48">
							<DropdownSub contentClass="select-none z-50" maxWidth={320} sideOffset={6}>
								<button
									slot="trigger"
									type="button"
									class="flex h-[1.6875rem] w-full cursor-pointer items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] outline-hidden select-none"
								>
									<span class="min-w-0 flex-1 truncate text-start">{$i18n.t('Ordering')}</span>
									<span class="truncate text-base-500 dark:text-base-400"
										>{sortKey === 'members' ? $i18n.t('Members') : $i18n.t('Name')}</span
									>
									<ChevronRight className="size-3.5 shrink-0 text-base-400 rtl:rotate-180" />
								</button>
								{#each [['name', 'Name'], ['members', 'Members']] as const as [value, label]}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={sortKey === value}
										on:click={() => {
											if (sortKey === value) return;
											sortKey = value;
											sortDirection = value === 'members' ? 'desc' : 'asc';
										}}
									>
										<span class="flex-1 text-start">{$i18n.t(label)}</span>
										{#if sortKey === value}<Check className="size-3! shrink-0" />{/if}
									</button>
								{/each}
								<hr class="border-base-50/30 dark:border-base-800/30" />
								{#each [['asc', 'Ascending'], ['desc', 'Descending']] as const as [value, label]}
									<button
										type="button"
										role="menuitemradio"
										aria-checked={sortDirection === value}
										on:click={() => (sortDirection = value)}
									>
										<span class="flex-1 text-start">{$i18n.t(label)}</span>
										{#if sortDirection === value}<Check className="size-3! shrink-0" />{/if}
									</button>
								{/each}
							</DropdownSub>
						</DropdownMenu>
					</Dropdown>

					<button
						type="button"
						class={iconButton}
						aria-label={$i18n.t('Create Team')}
						title={$i18n.t('Create Team')}
						on:click={() => (showCreate = true)}
					>
						<Plus className="size-3.5" strokeWidth="2" />
					</button>
				</div>
			</div>
		</div>

		<!-- A table like the user list's: the name (with the tree) and plain columns, no pills. -->
		{#if sections.length}
			<div
				class="max-w-full overflow-x-auto whitespace-nowrap"
				role="region"
				aria-label={$i18n.t('Teams')}
				tabindex="0"
			>
				<table class="w-full table-auto text-start text-sm text-base-500 dark:text-base-400">
					<thead
						class="text-xs text-base-800 uppercase bg-transparent dark:text-base-200 [&_button]:uppercase"
					>
						<tr class="border-b-[1.5px] border-base-50 dark:border-base-850/30">
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start">{$i18n.t('Name')}</th>
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start">{$i18n.t('Access')}</th>
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start">{$i18n.t('Members')}</th>
							<th scope="col" class="px-2.5 py-1.5 font-normal text-start"
								>{$i18n.t('Created at')}</th
							>
						</tr>
					</thead>
					{#each sections as section (section.label)}
						<tbody aria-label={section.label}>
							{#each section.rows as { team, depth } (team.id)}
								<tr
									class="group cursor-pointer text-xs transition hover:bg-base-50/60 dark:hover:bg-base-900"
									on:click={() => open(team)}
								>
									<th scope="row" class="relative py-1.5 font-normal text-start">
										{#each Array(Math.min(depth, 8)) as _, level}
											<span
												aria-hidden="true"
												class="pointer-events-none absolute top-0 bottom-0 border-s border-base-100 dark:border-base-900"
												style:inset-inline-start={`${level * 20 + 11}px`}
											></span>
										{/each}
										<div
											class="flex min-h-6 min-w-0 items-center gap-2 px-2.5"
											style:padding-left={`${Math.min(depth, 8) * 20 + 10}px`}
										>
											<span class="shrink-0 text-base-500 dark:text-base-400"
												><TeamIcon {team} className="size-3.5" /></span
											>
											<button
												type="button"
												class="line-clamp-1 text-start text-base-900 group-hover:underline dark:text-base-0"
												>{team.name}</button
											>
											{#if team.identifier}
												<span class="shrink-0">{team.identifier}</span>
											{/if}
											{#if team.description?.trim()}
												<span class="hidden min-w-0 truncate sm:block"
													>{team.description.trim()}</span
												>
											{/if}
											{#if team.archived_at}
												<span class="shrink-0">{$i18n.t('Archived')}</span>
											{/if}
										</div>
									</th>
									<td class="px-2.5 py-1.5">
										{team.is_private ? $i18n.t('Private') : $i18n.t('Public')}
									</td>
									<!-- $i18n.t('{{COUNT}} members') -->
									<td class="px-2.5 py-1.5 tabular-nums">{team.member_count ?? 0}</td>
									<td class="px-2.5 py-1.5 whitespace-nowrap">
										{dayjs(team.created_at * 1000)
											.locale($i18n.language)
											.format('LL')}
									</td>
								</tr>
							{/each}
						</tbody>
					{/each}
				</table>
			</div>
		{:else}
			<div class="flex w-full flex-col items-center justify-center py-16 pb-24">
				<div class="max-w-sm text-center text-base-900 dark:text-base-100">
					<div class="mb-1.5 text-sm">{$i18n.t('No teams found')}</div>
					<div class="text-center text-xs leading-5 text-base-500">
						{$i18n.t('Teams are created from the Teams section of the sidebar.')}
					</div>
				</div>
			</div>
		{/if}
	</div>

	<SponsorNotice />
{/if}
