<script lang="ts">
	import type i18nType from '$lib/i18n';
	import type { AppLayoutContext } from '$lib/types';
	import { getContext, onDestroy, onMount, type Snippet } from 'svelte';

	import { goto } from '$app/navigation';
	import { socket, type HomeWidget } from '$lib/stores';
	import { getArtifactById, type Artifact } from '$lib/apis/artifacts';

	import ArtifactFrame from '$lib/components/artifacts/ArtifactFrame.svelte';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	export let widget: HomeWidget;
	/** One of Home's own lists, shown in place of an artifact. */
	export let list: Snippet | undefined = undefined;
	export let name = '';
	/** Just added, so this is the moment to ask about its tools. */
	export let added = false;
	export let onRemove: () => void;
	/** For keyboards and touch; unset at that end. */
	export let onEarlier: (() => void) | undefined = undefined;
	export let onLater: (() => void) | undefined = undefined;
	export let onDrag: (dragging: boolean) => void;

	const i18n: typeof i18nType = getContext('i18n');
	const appLayout = getContext<AppLayoutContext | undefined>('appLayout');

	let artifact: Artifact | null = null;
	let unavailable = false;
	let frame: ArtifactFrame;
	let asked = false;
	let tile: HTMLElement;

	const open = () => {
		if (!artifact) return;
		const href = `/artifacts/${artifact.id}`;
		if (appLayout?.openPageTab) appLayout.openPageTab({ href, label: artifact.title });
		else goto(href);
	};

	const load = async () => {
		try {
			artifact = await getArtifactById(localStorage.token, widget.id);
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
		if (list) return;
		$socket?.on('events', onEvent);
		load();
	});
	onDestroy(() => $socket?.off('events', onEvent));
</script>

<div bind:this={tile} class="group/widget relative h-full w-full">
	<!-- Home draws nothing around a widget: its page decides how it looks. -->
	<div class="h-full w-full overflow-hidden">
		{#if list}
			{@render list()}
		{:else if artifact}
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
		{:else if unavailable}
			<div class="flex h-full items-center justify-center p-3 text-center text-xs text-base-400">
				{$i18n.t('Unavailable')}
			</div>
		{/if}
	</div>

	<!-- One control: click it for the menu, drag it to move the tile. -->
	<div class="widget-menu absolute top-0 left-1/2 -translate-x-1/2">
		<Dropdown align="center" closeOnSelect>
			<Tooltip content={`${$i18n.t('Drag to move')} · ${$i18n.t('Click for options')}`}>
				<button
					type="button"
					draggable="true"
					class="group/grip flex h-3 w-12 cursor-grab items-center justify-center active:cursor-grabbing"
					aria-label={$i18n.t('Options for {{name}}', {
						name: name || (artifact?.title ?? $i18n.t('Artifact'))
					})}
					on:dragstart={onDragStart}
					on:dragend={() => onDrag(false)}
				>
					<span
						class="h-[3px] w-6 rounded-full bg-base-900/15 transition-colors group-hover/grip:bg-base-900/35 group-aria-expanded/grip:bg-base-900/35 dark:bg-base-0/20 dark:group-hover/grip:bg-base-0/40 dark:group-aria-expanded/grip:bg-base-0/40"
					></span>
				</button>
			</Tooltip>
			<DropdownMenu slot="content" className="w-40">
				{#if onEarlier}
					<button type="button" on:click={onEarlier}>{$i18n.t('Move earlier')}</button>
				{/if}
				{#if onLater}
					<button type="button" on:click={onLater}>{$i18n.t('Move later')}</button>
				{/if}
				<button type="button" on:click={onRemove}>{$i18n.t('Remove from Home')}</button>
			</DropdownMenu>
		</Dropdown>
	</div>
</div>

<style>
	/* Touch has no hover, so it always shows the menu. */
	@media (hover: hover) {
		.widget-menu {
			opacity: 0;
		}
		.group\/widget:hover .widget-menu,
		.group\/widget:focus-within .widget-menu {
			opacity: 1;
		}
	}
</style>
