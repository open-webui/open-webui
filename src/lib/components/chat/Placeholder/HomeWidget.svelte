<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type i18nType from '$lib/i18n';
	import type { AppLayoutContext } from '$lib/types';
	import { getContext, onDestroy, onMount, type Snippet } from 'svelte';
	import { fade } from 'svelte/transition';

	import { goto } from '$app/navigation';
	import { homeBuiltinOf, isHomeOwn, socket, type HomeWidget } from '$lib/stores';
	import { getArtifactById, type Artifact } from '$lib/apis/artifacts';

	import ArtifactFrame from '$lib/components/artifacts/ArtifactFrame.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	export let widget: HomeWidget;
	/** What Home itself has, and built-in widgets, are given with their name; an artifact brings its own. */
	export let name = '';
	export let children: Snippet | undefined = undefined;
	/** Just added, so this is the moment to ask about its tools. */
	export let added = false;
	/** Home is being edited: the tile can be moved and removed, and what is in it isn't used. */
	export let editing = false;
	/** What else this widget's menu has. */
	export let options: Snippet<[HomeWidget]> | undefined = undefined;
	export let moves: Snippet<[HomeWidget, string]>;
	/** Unset for what Home can't do without. */
	export let onRemove: (() => void) | undefined = undefined;
	export let onDrag: (dragging: boolean) => void;

	const i18n: typeof i18nType = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	const own = isHomeOwn(widget.id) || !!homeBuiltinOf(widget.id);
	let artifact: Artifact | null = null;
	let unavailable = false;
	let frame: ArtifactFrame;
	let asked = false;
	let tile: HTMLElement;
	$: label = name || (artifact?.title ?? $i18n.t('Artifact'));

	const open = () => {
		if (!artifact) return;
		const href = `/artifacts/${artifact.id}`;
		if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: artifact.title });
		else goto(href);
	};

	const load = async () => {
		try {
			artifact = await getArtifactById(getAccessToken(), widget.id);
			unavailable = false;
		} catch {
			artifact = null;
			unavailable = true;
		}
	};

	const onEvent = (event: { data?: { type?: string; data?: { id?: string } } }) => {
		const { type, data } = event?.data ?? {};
		if (
			data?.id === widget.id &&
			['artifact:updated', 'artifact:access:updated', 'artifact:deleted'].includes(type ?? '')
		)
			load();
	};

	const onDragStart = (event: DragEvent) => {
		event.stopPropagation();
		event.dataTransfer?.setData('application/x-home-widget', widget.id);
		event.dataTransfer?.setDragImage(tile, tile.offsetWidth / 2, 10);
		// Covering the pages at once would end the drag before it starts.
		setTimeout(() => onDrag(true));
	};

	onMount(() => {
		if (own) return;
		$socket?.on('events', onEvent);
		load();
	});
	onDestroy(() => $socket?.off('events', onEvent));
</script>

<div bind:this={tile} class="group/widget relative h-full w-full">
	<!-- Home draws nothing around a widget: its page decides how it looks. -->
	<div class="h-full w-full {own ? '' : 'overflow-hidden'}" inert={editing}>
		{#if own}
			{@render children?.()}
		{:else if artifact}
			<div class="h-full w-full" in:fade={{ duration: 200 }}>
				<ArtifactFrame
					bind:this={frame}
					{artifact}
					widget
					onOpen={open}
					onReady={() => {
						if (!added || asked) return;
						asked = true;
						frame.allowTools();
					}}
				/>
			</div>
		{:else if unavailable}
			<div class="flex h-full items-center justify-center p-3 text-center text-xs text-base-400">
				{$i18n.t('Unavailable')}
			</div>
		{/if}
	</div>

	<!-- One control: click it for the menu, drag it to move the tile. -->
	{#if editing}
		<div class="absolute top-0 left-1/2 -translate-x-1/2">
			<Dropdown align="center" closeOnSelect>
				<Tooltip content={`${$i18n.t('Drag to move')} · ${$i18n.t('Click for options')}`}>
					{@render grip($i18n.t('Options for {{name}}', { name: label }))}
				</Tooltip>
				<DropdownMenu slot="content" className="w-40">
					{@render options?.(widget)}
					{@render moves(widget, label)}
					{#if onRemove}
						<hr class="border-base-50/30 dark:border-base-800/30" />
						<button type="button" on:click={onRemove}>{$i18n.t('Remove from Home')}</button>
					{/if}
				</DropdownMenu>
			</Dropdown>
		</div>
	{/if}
</div>

{#snippet grip(label: string)}
	<button
		type="button"
		draggable="true"
		data-focus-row={widget.id}
		class="group/grip flex h-3 w-12 cursor-grab items-center justify-center active:cursor-grabbing"
		aria-label={label}
		on:dragstart={onDragStart}
		on:dragend={() => onDrag(false)}
	>
		<span
			class="h-[2px] w-6 rounded-full bg-base-900/15 transition-colors group-hover/grip:bg-base-900/35 group-aria-expanded/grip:bg-base-900/35 dark:bg-base-0/20 dark:group-hover/grip:bg-base-0/40 dark:group-aria-expanded/grip:bg-base-0/40"
		></span>
	</button>
{/snippet}
