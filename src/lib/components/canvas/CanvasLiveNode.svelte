<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import { Handle, NodeResizer, Position, type NodeProps } from '@xyflow/svelte';

	import { socket } from '$lib/stores';
	import { getAccessToken } from '$lib/stores/session';
	import { getArtifactById, type Artifact } from '$lib/apis/artifacts';
	import type { CanvasNode } from '$lib/apis/canvases';
	import ArtifactFrame from '$lib/components/artifacts/ArtifactFrame.svelte';
	import Link from '$lib/components/icons/Link.svelte';
	import CanvasFileActions from './CanvasFileActions.svelte';
	import CanvasFilePreview from './CanvasFilePreview.svelte';
	import CanvasPage from './CanvasPage.svelte';
	import { colorValue, type CanvasContext } from './elements';

	type $$Props = NodeProps;
	export let id: $$Props['id'];
	export let data: $$Props['data'];
	export let selected: $$Props['selected'] = false;

	const i18n: typeof i18nType = getContext('i18n');
	const canvas = getContext<CanvasContext>('canvas');
	const { refs, others, joined, snap } = canvas;

	let box: HTMLDivElement;
	let page: CanvasPage | undefined;
	let frame: ArtifactFrame | undefined;
	let preview: CanvasFilePreview | undefined;
	// A page takes the pointer only while it is used, so the canvas can be moved and zoomed over it; its title still
	// moves it then.
	let using = false;
	// It starts once it comes into view, and then keeps running.
	let started = false;

	let artifact: Artifact | null = null;
	let unavailable = false;

	$: node = data.node as CanvasNode;
	$: color = colorValue(node.color);
	$: seenBy = $others[id] ?? [];
	$: file = node.type === 'html' ? node.file : undefined;
	$: stored = node.type === 'file' ? node.file : undefined;
	$: artifactId = node.type === 'ref' ? node.ref?.id : undefined;
	$: title = artifact?.title ?? $refs[id]?.title ?? node.label ?? '';
	$: href = artifact && `/artifacts/${artifact.id}`;
	// A new page's height decides where it goes, so it doesn't wait to be seen.
	$: if (node.fit) started = true;

	let loading: Promise<void> | null = null;
	const loadArtifact = async (artifactId: string) => {
		try {
			artifact = await getArtifactById(getAccessToken(), artifactId);
			unavailable = false;
		} catch {
			artifact = null;
			unavailable = true;
		}
	};
	$: if (started && artifactId) loading = loadArtifact(artifactId);

	const onEvent = (event: { data?: { type?: string; data?: { id?: string } } }) => {
		const { type, data } = event?.data ?? {};
		if (
			started &&
			artifactId &&
			data?.id === artifactId &&
			['artifact:updated', 'artifact:access:updated', 'artifact:deleted'].includes(type ?? '')
		)
			loading = loadArtifact(artifactId);
	};

	$: usable = !!(file || stored || artifact);
	// A click on the node uses it, unless it was one of several being picked. A drag is no click, and only moves it.
	const use = async (event: MouseEvent | KeyboardEvent) => {
		if (event.shiftKey || event.metaKey || event.ctrlKey) return;
		// The canvas selects it on this same click, with the tools that select.
		await tick();
		if (usable && selected) using = true;
	};
	$: if (!selected) using = false;

	const draw = async () => {
		started = true;
		await tick();
		await loading;
		await tick();
		return (await (page ?? frame ?? preview)?.draw()) ?? null;
	};

	const nodeOf = (element?: Element) => element?.closest('.svelte-flow__node');

	onMount(() => {
		const observer = new IntersectionObserver(([entry]) => {
			if (!entry.isIntersecting) return;
			started = true;
			observer.disconnect();
		});
		observer.observe(box);
		canvas.pictures.set(id, draw);
		$socket?.on('events', onEvent);
		return () => observer.disconnect();
	});
	onDestroy(() => {
		canvas.pictures.delete(id);
		$socket?.off('events', onEvent);
	});
</script>

<svelte:window
	on:pointerdown|capture={(event) => {
		if (using && !nodeOf(box)?.contains(event.target as Element)) using = false;
	}}
	on:keydown={(event) => {
		if (event.key === 'Escape') using = false;
		// With the keyboard, on the node itself.
		if (event.key === 'Enter' && event.target === nodeOf(box)) use(event);
	}}
/>

<NodeResizer
	isVisible={selected && canvas.canEdit}
	minWidth={80}
	minHeight={40}
	onResizeEnd={(_, params) =>
		canvas.updateNode(id, {
			x: Math.round(params.x),
			y: Math.round(params.y),
			width: Math.round(params.width),
			height: Math.round(params.height),
			fit: undefined
		})}
/>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<!-- svelte-ignore a11y_click_events_have_key_events -->
<div
	bind:this={box}
	class="group/live relative size-full {$joined.has(id) ? 'canvas-joined' : ''} {$snap?.nodeId ===
	id
		? 'canvas-snap'
		: ''}"
	style={seenBy.length ? `outline: 2px solid ${seenBy[0].color}; outline-offset: 3px;` : ''}
	on:click={use}
	on:dblclick|stopPropagation
>
	<!-- As wide as the node, to take hold of it by. -->
	<div
		class="absolute bottom-full left-0 flex w-full items-center gap-1 pb-1 text-[0.6875rem] text-base-500"
	>
		<div class="min-w-0 flex-1 truncate">
			{#if href}
				<a
					{href}
					draggable="false"
					class="hover:underline"
					on:click|preventDefault|stopPropagation={() => canvas.open(href)}>{title}</a
				>
			{:else}
				{#if node.source}<Link className="me-0.5 inline size-3" />{/if}{title ||
					$i18n.t('Untitled')}
			{/if}
		</div>
		{#if stored}
			<div
				class="flex shrink-0 gap-1 transition focus-within:opacity-100 group-hover/live:opacity-100 {using
					? ''
					: 'opacity-0'}"
				on:click|stopPropagation
			>
				<CanvasFileActions {id} {node} />
			</div>
		{/if}
	</div>

	<div
		class="relative size-full overflow-hidden rounded-lg border border-base-300 bg-base-0 dark:border-base-700 dark:bg-base-950 {using
			? 'nodrag nokey nowheel'
			: ''}"
		style={color
			? `border-color: ${color};`
			: using
				? 'border-color: var(--canvas-selection);'
				: ''}
	>
		<div class="size-full {using ? '' : 'pointer-events-none'}">
			{#if unavailable}
				<div class="flex size-full items-center justify-center text-[0.8125rem] text-base-400">
					{$i18n.t('Not available')}
				</div>
			{:else if started && file}
				<CanvasPage
					bind:this={page}
					{file}
					{title}
					onDrawn={(height) => canvas.fitPage(id, height)}
				/>
			{:else if started && stored}
				<CanvasFilePreview bind:this={preview} {id} file={stored} name={node.name ?? ''} {using} />
			{:else if artifact}
				<ArtifactFrame bind:this={frame} {artifact} embedded />
			{/if}
		</div>
	</div>

	{#if seenBy.length}
		<div
			class="pointer-events-none absolute top-full right-0 mt-1 rounded px-1 text-[0.625rem] whitespace-nowrap text-white"
			style="background: {seenBy[0].color};"
		>
			{seenBy.map((other) => other.name).join(', ')}
		</div>
	{/if}

	{#each [Position.Top, Position.Right, Position.Bottom, Position.Left] as position}
		<Handle
			type="source"
			{position}
			id={position}
			isConnectable={canvas.canEdit}
			class="canvas-handle {$snap?.nodeId === id && $snap.side === position
				? 'canvas-snap-side'
				: ''}"
		/>
	{/each}
</div>
