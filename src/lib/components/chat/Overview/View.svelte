<script lang="ts">
	import { onMount, tick } from 'svelte';
	import {
		useSvelteFlow,
		useNodesInitialized,
		useStore,
		type Edge,
		type Node
	} from '@xyflow/svelte';

	import { writable } from 'svelte/store';
	import { user } from '$lib/stores';

	import '@xyflow/svelte/dist/style.css';

	import CustomNode from './Node.svelte';
	import Flow from './Flow.svelte';
	import { getChatContext } from '$lib/components/chat/context';

	const { models } = getChatContext();

	const { width, height } = useStore();

	const { fitView } = useSvelteFlow();
	const nodesInitialized = useNodesInitialized();

	export let history;
	export let onNodeClick;
	export let chatUser = null;

	type LayoutDirection = 'vertical' | 'horizontal';
	type PositionMapEntry = {
		id: string;
		level: number;
		position: number;
	};

	let pinned = false;
	let focusedId: string | null = null;
	let frame = 0;

	const nodes = writable<Node[]>([]);
	const edges = writable<Edge[]>([]);

	let layoutDirection: LayoutDirection = 'vertical';

	const nodeTypes = {
		custom: CustomNode
	};

	// Re-centre only when the current message moves; streamed tokens redraw at most once per frame
	$: if (history) {
		if (history.currentId !== focusedId) {
			cancelAnimationFrame(frame);
			frame = 0;
			drawFlow(layoutDirection);
			focusCurrent();
		} else if (!frame) {
			frame = requestAnimationFrame(() => {
				frame = 0;
				drawFlow(layoutDirection);
			});
		}
	}

	$: if (!pinned) focusCurrent();

	const focusCurrent = async () => {
		focusedId = history?.currentId ?? null;
		if (focusedId && !pinned) {
			await tick();
			await fitView({ nodes: [{ id: focusedId }] });
		}
	};

	const drawFlow = async (direction: LayoutDirection) => {
		const nodeList: Node[] = [];
		const edgeList: Edge[] = [];
		const rootFontSize = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
		const nodeWidth = 15 * rootFontSize;
		const nodeHeight = 5 * rootFontSize;
		const levelOffset = direction === 'vertical' ? nodeHeight + 70 : nodeWidth + 60;
		const siblingOffset = direction === 'vertical' ? nodeWidth + 60 : nodeHeight + 70;

		// Map to keep track of node positions at each level
		let positionMap = new Map<string, PositionMapEntry>();

		// Create nodes and map children to ensure alignment in width
		const childrenMap = new Map<string, string[]>();
		const rootIds: string[] = [];

		Object.keys(history.messages).forEach((id) => {
			const message = history.messages[id];
			if (!message) return;

			if (message.parentId && history.messages[message.parentId]) {
				const children = childrenMap.get(message.parentId) ?? [];
				children.push(id);
				childrenMap.set(message.parentId, children);
			} else {
				rootIds.push(id);
			}
		});

		let nextPosition = 0;

		const placeNode = (id: string, level: number): number => {
			const message = history.messages[id];
			const childrenIds = [
				...new Set<string>([...(message.childrenIds ?? []), ...(childrenMap.get(id) ?? [])])
			].filter((childId) => history.messages[childId]?.parentId === id);
			const childPositions = childrenIds.map((childId) => placeNode(childId, level + 1));
			const position =
				childPositions.length === 0
					? nextPosition++
					: (childPositions[0] + childPositions[childPositions.length - 1]) / 2;

			positionMap.set(id, { id: message.id, level, position });
			return position;
		};

		rootIds.forEach((rootId) => placeNode(rootId, 0));

		// Adjust positions based on siblings count to centralize vertical spacing
		Object.keys(history.messages).forEach((id) => {
			const pos = positionMap.get(id);
			if (!pos) return;

			const x = direction === 'vertical' ? pos.position * siblingOffset : pos.level * levelOffset;
			const y = direction === 'vertical' ? pos.level * levelOffset : pos.position * siblingOffset;

			nodeList.push({
				id: pos.id,
				type: 'custom',
				data: {
					user: chatUser ?? $user,
					message: history.messages[id],
					model: ($models ?? []).find((model) => model.id === history.messages[id].model),
					direction
				},
				position: { x, y }
			});

			// Create edges
			const parentId = history.messages[id].parentId;
			if (parentId) {
				edgeList.push({
					id: parentId + '-' + pos.id,
					source: parentId,
					target: pos.id,
					selectable: false,
					class: ' dark:fill-base-300 fill-base-300',
					type: 'smoothstep',
					animated: history.currentId === id || recurseCheckChild(id, history.currentId)
				});
			}
		});

		await edges.set([...edgeList]);
		await nodes.set([...nodeList]);
	};

	const recurseCheckChild = (nodeId: string, currentId: string): boolean => {
		const node = history.messages[nodeId];
		return (
			node.childrenIds &&
			node.childrenIds.some((id: string) => id === currentId || recurseCheckChild(id, currentId))
		);
	};

	const setLayoutDirection = (direction: LayoutDirection) => {
		layoutDirection = direction;
		drawFlow(layoutDirection);
	};

	onMount(() => {
		drawFlow(layoutDirection);

		const stopNodesInitialized = nodesInitialized.subscribe(async (initialized) => {
			if (initialized && !pinned) {
				await tick();
				await fitView({ nodes: [{ id: history.currentId }] });
			}
		});
		const stopWidth = width.subscribe((value) => {
			if (value && !pinned) {
				fitView({ nodes: [{ id: history.currentId }] });
			}
		});
		const stopHeight = height.subscribe((value) => {
			if (value && !pinned) {
				fitView({ nodes: [{ id: history.currentId }] });
			}
		});

		return () => {
			console.log('Overview destroyed');
			cancelAnimationFrame(frame);
			stopNodesInitialized();
			stopWidth();
			stopHeight();
			nodes.set([]);
			edges.set([]);
		};
	});
</script>

<div class="w-full h-full relative">
	{#if $nodes.length > 0}
		<Flow
			{nodes}
			{nodeTypes}
			{edges}
			{setLayoutDirection}
			{layoutDirection}
			bind:pinned
			on:nodeclick={(e) => {
				onNodeClick(e.detail);
				// The click already moved the current message; keep the clicked node in view instead
				focusedId = history.currentId;
				const clickedMessageId = e.detail.node.data.message.id as string;
				if (!pinned) {
					fitView({ nodes: [{ id: clickedMessageId }] });
				}
			}}
		/>
	{/if}
</div>
