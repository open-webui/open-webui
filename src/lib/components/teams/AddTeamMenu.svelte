<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext, tick } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { mobile } from '$lib/stores';
	import { joinTeamById, type Team } from '$lib/apis/teams';

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import Plus from '$lib/components/layout/Sidebar/icons/Plus.svelte';
	import Search from '$lib/components/layout/Sidebar/icons/Search.svelte';
	import TeamIcon from './TeamIcon.svelte';

	const i18n = getContext<any>('i18n');

	// Teams the user can see but isn't in (getJoinableTeams).
	export let teams: Team[] = [];
	export let onCreate: (() => void) | null = null;
	export let onOpen: (team: Team) => void = () => {};
	export let onJoined: () => void = () => {};

	let show = false;
	let query = '';
	let searchInput: HTMLInputElement;
	let joining: string | null = null;

	$: shown = teams.filter(
		(team) => !query.trim() || team.name.toLowerCase().includes(query.trim().toLowerCase())
	);

	const join = async (team: Team) => {
		joining = team.id;
		const res = await joinTeamById(getAccessToken(), team.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		joining = null;
		if (res) {
			show = false;
			onJoined();
			onOpen(team);
		}
	};
</script>

<!-- The section's +, GitBar's branch picker pattern: search the teams to join, then create. -->
<Dropdown
	role="dialog"
	ariaLabel={$i18n.t('Add')}
	bind:show
	align="start"
	onOpenChange={async (state) => {
		if (!state) return;
		query = '';
		await tick();
		if (!$mobile) searchInput?.focus();
	}}
>
	<button
		type="button"
		class="flex h-7 w-7 items-center justify-center rounded-lg text-base-300 transition-colors duration-100 hover:text-base-500 dark:text-base-600 dark:hover:text-base-400"
		aria-label={$i18n.t('Add')}
	>
		<Tooltip content={$i18n.t('Add')}>
			<Plus className="size-3.5" />
		</Tooltip>
	</button>

	<div slot="content">
		<DropdownMenu className="w-[10.625rem]">
			{#if teams.length > 0}
				<div class="mx-2 flex h-7 items-center gap-2">
					<Search className="size-3.5 shrink-0 text-base-300 dark:text-base-600" />
					<div class="sr-only" aria-live="polite" aria-atomic="true">
						{#if query}
							{shown.length === 0
								? $i18n.t('No results found')
								: shown.length === 1
									? $i18n.t('1 item')
									: $i18n.t('{{count}} items', { count: shown.length })}
						{/if}
					</div>
					<input
						bind:this={searchInput}
						class="min-w-0 flex-1 bg-transparent text-[0.8125rem] outline-hidden placeholder:text-base-300 dark:placeholder:text-base-600"
						aria-label={$i18n.t('Search')}
						placeholder={$i18n.t('Search')}
						bind:value={query}
					/>
				</div>
				<div
					role={shown.length ? 'menu' : undefined}
					class="max-h-60 overflow-y-auto py-0.5 scrollbar-hidden"
				>
					{#each shown as team (team.id)}
						<!-- Picking a team joins it and opens it. -->
						<button
							type="button"
							class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-start text-[0.8125rem] hover:bg-base-50/60 disabled:opacity-60 dark:hover:bg-base-800/60"
							disabled={joining !== null}
							on:click={() => join(team)}
						>
							<TeamIcon {team} className="size-3.5" />
							<span class="truncate">{team.name}</span>
						</button>
					{:else}
						<div class="px-2 py-1.5 text-xs text-base-400 dark:text-base-500">
							{$i18n.t('No results found')}
						</div>
					{/each}
				</div>
				{#if onCreate}<hr />{/if}
			{/if}
			{#if onCreate}
				<div role="menu" class="dropdown-items">
					<button
						type="button"
						on:click={() => {
							show = false;
							onCreate?.();
						}}><Plus className="size-3.5" />{$i18n.t('Create Team')}</button
					>
				</div>
			{/if}
		</DropdownMenu>
	</div>
</Dropdown>
