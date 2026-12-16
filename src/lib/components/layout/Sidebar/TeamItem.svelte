<script context="module" lang="ts">
	// Drag data can't be read until the drop, so the dragged team is kept here, as folders do.
	let draggedTeamId: string | null = null;
</script>

<script lang="ts">
	import { getContext, tick } from 'svelte';
	import { page } from '$app/stores';

	import { mobile, showSidebar, teams, user } from '$lib/stores';
	import type { Team } from '$lib/apis/teams';

	import DragGhost from '$lib/components/common/DragGhost.svelte';
	import TeamIcon from '$lib/components/teams/TeamIcon.svelte';
	import TeamMenu from '$lib/components/teams/TeamMenu.svelte';
	import TeamModal from '$lib/components/teams/TeamModal.svelte';
	import MoreHorizontal from './icons/MoreHorizontal.svelte';
	import ChevronDown from './icons/ChevronDown.svelte';
	import ChevronRight from './icons/ChevronRight.svelte';

	const i18n = getContext<any>('i18n');

	export let team: Team;
	/** Moves a team under another (or to the top level with null); the sidebar saves it. */
	export let onMove: (id: string, parentId: string | null) => void;

	// Which teams are open is a per-browser convenience, like a collapsed section.
	const OPEN_KEY = 'sidebar-open-teams';
	const openIds = (): string[] => {
		try {
			return JSON.parse(localStorage.getItem(OPEN_KEY) ?? '[]');
		} catch {
			return [];
		}
	};
	let open = openIds().includes(team.id);
	const toggle = () => {
		open = !open;
		try {
			const ids = new Set(openIds());
			if (open) ids.add(team.id);
			else ids.delete(team.id);
			localStorage.setItem(OPEN_KEY, JSON.stringify([...ids]));
		} catch {
			// Storage can be unavailable; the team still opens for this page view.
		}
	};

	// The team's name opens its page; its tabs (Folders, Members) stay on the page, so only sub-teams nest here.
	$: onTeam = $page.url.pathname === `/teams/${team.id}`;
	$: subTeams = $teams.filter((item) => item.parent_id === team.id && !item.archived_at);

	// Who can edit the team, as on its page: owners and admins, or members when Edit Team → Permissions allows it.
	$: canManageTeam =
		!team.archived_at &&
		(team.role === 'owner' ||
			$user?.role === 'admin' ||
			(!!team.role && team.permissions?.manage_team === 'member'));
	let showEdit = false;

	// Owners nest teams by dragging one onto another, as in Linear; there is no New Sub-team button.
	$: canMove = team.role === 'owner' && !team.archived_at;
	let dragged = false;
	let draggedOver = false;
	let x = 0;
	let y = 0;

	// A team can't go under itself or one of its own sub-teams.
	const isBelow = (id: string, ancestorId: string): boolean => {
		for (let current = $teams.find((item) => item.id === id); current?.parent_id; ) {
			if (current.parent_id === ancestorId) return true;
			current = $teams.find((item) => item.id === current?.parent_id);
		}
		return false;
	};
	const canDrop = () =>
		canMove &&
		!!draggedTeamId &&
		draggedTeamId !== team.id &&
		$teams.find((item) => item.id === draggedTeamId)?.parent_id !== team.id &&
		!isBelow(team.id, draggedTeamId);

	$: moveTargets = $teams.filter(
		(item) =>
			item.id !== team.id &&
			item.role === 'owner' &&
			!item.archived_at &&
			!isBelow(item.id, team.id)
	);
	const moveHandler = async (parentId: string | null) => {
		const id = team.id;
		await onMove(id, parentId);
		await tick();
		if (document.activeElement === document.body) {
			(
				document.querySelector<HTMLElement>(`#sidebar a[href="/teams/${id}"]`) ??
				document.querySelector<HTMLElement>(`#sidebar a[href="/teams/${parentId}"]`)
			)?.focus();
		}
	};

	const onDragStart = (e: DragEvent) => {
		e.stopPropagation();
		e.dataTransfer?.setDragImage(new Image(), 0, 0);
		e.dataTransfer?.setData('text/plain', JSON.stringify({ type: 'team', id: team.id }));
		e.dataTransfer?.setData('application/x-open-webui-drag', '');
		draggedTeamId = team.id;
		dragged = true;
	};
	const onDragEnd = () => {
		draggedTeamId = null;
		dragged = false;
	};
	const onDragOver = (e: DragEvent) => {
		if (!canDrop()) return;
		e.preventDefault();
		e.stopPropagation();
		draggedOver = true;
	};
	const onDrop = (e: DragEvent) => {
		draggedOver = false;
		if (!canDrop() || !draggedTeamId) return;
		e.preventDefault();
		e.stopPropagation();
		onMove(draggedTeamId, team.id);
		open = true;
	};

	const rowState = (current: boolean) =>
		current
			? 'bg-base-1000/[0.035] dark:bg-base-0/[0.045]'
			: 'hover:bg-base-100 dark:hover:bg-base-900';
</script>

{#if dragged && x && y}
	<DragGhost {x} {y}>
		<div
			class="w-fit max-w-40 rounded-lg bg-base-0/95 px-2.5 py-1.5 text-xs text-base-600 shadow-sm ring-1 ring-base-1000/5 dark:bg-base-850/95 dark:text-base-300 dark:ring-base-0/10"
		>
			<div class="flex items-center gap-1.5">
				<TeamIcon {team} className="size-3.5" />
				<div class="min-w-0 truncate">{team.name}</div>
			</div>
		</div>
	</DragGhost>
{/if}

<!-- A team dropped anywhere in this item but an allowed row stays put; only the section heading
	or the list's empty space moves it to the top level. -->
<!-- svelte-ignore a11y-no-static-element-interactions -->
<div
	class="w-full"
	class:opacity-50={dragged}
	on:dragover={(e) => draggedTeamId && e.stopPropagation()}
	on:drop={(e) => draggedTeamId && e.stopPropagation()}
>
	<!-- svelte-ignore a11y-no-static-element-interactions -->
	<div
		class="group relative flex w-full items-center gap-1.5 rounded-xl px-1.5 py-1 transition {rowState(
			onTeam
		)}"
		draggable={canMove && !$mobile}
		on:dragstart={onDragStart}
		on:drag={(e) => {
			x = e.clientX;
			y = e.clientY;
		}}
		on:dragend={onDragEnd}
		on:dragover={onDragOver}
		on:dragleave={() => (draggedOver = false)}
		on:drop={onDrop}
	>
		{#if draggedOver}
			<div
				class="pointer-events-none absolute inset-0 z-50 rounded-xl bg-base-1000/[0.02] ring-1 ring-inset ring-base-1000/10 dark:bg-base-0/[0.02] dark:ring-base-0/10"
			></div>
		{/if}
		{#if subTeams.length}
			<button
				class="rounded-lg p-1 text-base-600 transition-all hover:bg-base-100 dark:text-base-400 dark:hover:bg-base-900"
				aria-label={open
					? $i18n.t('Collapse {{name}}', { name: team.name })
					: $i18n.t('Expand {{name}}', { name: team.name })}
				aria-expanded={open}
				on:click={toggle}
			>
				<div class="flex transition-all group-hover:hidden">
					<TeamIcon {team} className="size-3.5" />
				</div>
				<div class="hidden p-[0.0625rem] transition-all group-hover:flex">
					{#if open}
						<ChevronDown className="size-3" strokeWidth="1.5" />
					{:else}
						<ChevronRight className="size-3" strokeWidth="1.5" />
					{/if}
				</div>
			</button>
		{:else}
			<span class="flex p-1 text-base-600 dark:text-base-400"
				><TeamIcon {team} className="size-3.5" /></span
			>
		{/if}
		<a
			href="/teams/{team.id}"
			class="-my-1 -ms-1.5 flex min-w-0 flex-1 items-center self-stretch ps-1.5"
			aria-label={team.name}
			draggable="false"
			on:click={() => {
				if ($mobile) showSidebar.set(false);
			}}
		>
			<div class="min-w-0 truncate">{team.name}</div>
		</a>

		{#if canManageTeam}
			<!-- The folder row's ⋯, shown on hover. -->
			<div
				class="hover-reveal absolute end-2 z-10 flex items-center self-center pointer-coarse:pointer-events-auto! pointer-coarse:opacity-100! dark:text-base-300"
			>
				<TeamMenu
					align="start"
					onEdit={() => (showEdit = true)}
					onMove={canMove ? moveHandler : null}
					parentId={team.parent_id}
					{moveTargets}
				>
					<div
						class="m-0 flex size-5 touch-auto items-center justify-center self-center transition dark:hover:text-base-0"
					>
						<MoreHorizontal className="size-3.5" strokeWidth="2" />
					</div>
				</TeamMenu>
			</div>
		{/if}
	</div>

	{#if canManageTeam}
		<TeamModal
			bind:show={showEdit}
			{team}
			onSaved={(next) =>
				teams.update((list) => list.map((item) => (item.id === next.id ? next : item)))}
		/>
	{/if}

	{#if open && subTeams.length}
		<div
			class="mt-[0.0625rem] ms-3 flex flex-col border-s border-base-100 ps-1 dark:border-base-900"
		>
			{#each subTeams as subTeam (subTeam.id)}
				<svelte:self team={subTeam} {onMove} />
			{/each}
		</div>
	{/if}
</div>
