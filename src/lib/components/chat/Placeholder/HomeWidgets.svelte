<script lang="ts">
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';
	import type i18nType from '$lib/i18n';

	import { settings, type HomeWidget as SavedWidget } from '$lib/stores';
	import { updateUserSettings } from '$lib/apis/users';
	import HomeWidget from './HomeWidget.svelte';

	const i18n: typeof i18nType = getContext('i18n');

	// The grid is fine enough to feel free, while edges still line up. A narrow pane shows half as many steps.
	const STEPS = 8;
	const SMALLEST = 2;
	const GAP = 10;
	const ROW = 69;

	// Half of Home's width until it is resized.
	type Widget = Required<SavedWidget>;
	const DEFAULT_SIZE = { w: STEPS / 2, h: 2 };

	let width = 0;
	let draggedId: string | null = null;
	let resizingId: string | null = null;

	$: widgets = ($settings?.homeWidgets ?? []).map(
		({ id, w, h }): Widget => ({ id, w: w ?? DEFAULT_SIZE.w, h: h ?? DEFAULT_SIZE.h })
	);
	// Moving a frame in the document loads its page again, so tiles stay put there and only their order changes.
	$: tiles = [...widgets].sort((a, b) => (a.id < b.id ? -1 : 1));
	$: steps = width && width < 512 ? STEPS / 2 : STEPS;
	$: spanOf = (widget: Widget) => Math.min(widget.w, steps);
	// A single short row is centered under the message box rather than leaving a gap at its end.
	$: columns = Math.min(
		widgets.reduce((sum, widget) => sum + spanOf(widget), 0),
		steps
	);

	// Widgets that were here when Home opened were asked about before; later ones are new.
	const opened = new Set(($settings?.homeWidgets ?? []).map(({ id }) => id));

	const show = (homeWidgets: Widget[]) => settings.set({ ...$settings, homeWidgets });
	const save = async (homeWidgets: Widget[]) => {
		show(homeWidgets);
		await updateUserSettings(localStorage.token, { ui: { homeWidgets } }).catch((error) =>
			toast.error(`${error}`)
		);
	};

	const moved = (id: string, to: number) => {
		const next = widgets.filter((widget) => widget.id !== id);
		next.splice(to, 0, widgets.find((widget) => widget.id === id)!);
		return next;
	};

	const resized = (widget: Widget, w: number, h: number) => {
		const span = Math.max(SMALLEST, Math.min(Math.round(w), steps));
		const next = {
			id: widget.id,
			// As wide as a narrow pane goes says nothing about how wide it is on a wide one.
			w: span === steps && widget.w > steps ? widget.w : span,
			h: Math.max(SMALLEST, Math.min(Math.round(h), STEPS))
		};
		return widgets.map((item) => (item.id === widget.id ? next : item));
	};

	const onResizeStart = (event: PointerEvent, widget: Widget) => {
		if (event.button) return;
		event.preventDefault();
		const handle = event.currentTarget as HTMLElement;
		handle.setPointerCapture(event.pointerId);
		resizingId = widget.id;

		const { offsetWidth, offsetHeight } = handle.parentElement!;
		const column = (width - GAP * (steps - 1)) / steps + GAP;
		// A centered row grows to both sides, so its edge follows the pointer at half the speed.
		const pace = (columns < steps ? 2 : 1) * (document.documentElement.dir === 'rtl' ? -1 : 1);
		const onMove = (move: PointerEvent) =>
			show(
				resized(
					widget,
					(offsetWidth + GAP + (move.clientX - event.clientX) * pace) / column,
					(offsetHeight + GAP + move.clientY - event.clientY) / (ROW + GAP)
				)
			);
		const onEnd = () => {
			handle.removeEventListener('pointermove', onMove);
			resizingId = null;
			save(widgets);
		};
		handle.addEventListener('pointermove', onMove);
		handle.addEventListener('lostpointercapture', onEnd, { once: true });
	};

	const onResizeKeydown = (event: KeyboardEvent, widget: Widget) => {
		const [x, y] =
			{ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key] ??
			[];
		if (x === undefined) return;
		event.preventDefault();
		save(resized(widget, spanOf(widget) + x, widget.h + y!));
	};
</script>

{#if widgets.length}
	<!-- Widgets have padding of their own, so the section sits closer to its neighbours. -->
	<div class="-mt-3 mb-2 text-start" bind:clientWidth={width}>
		<ul
			class="grid justify-center"
			style="gap: {GAP}px; grid-auto-flow: dense; grid-auto-rows: {ROW}px; grid-template-columns: repeat({columns}, {(width -
				GAP * (steps - 1)) /
				steps}px)"
			aria-label={$i18n.t('Widgets')}
		>
			{#each tiles as widget (widget.id)}
				{@const position = widgets.indexOf(widget)}
				<li
					class="group/tile relative transition-opacity"
					class:opacity-40={draggedId === widget.id}
					style="order: {position}; grid-column: span {spanOf(widget)}; grid-row: span {widget.h}"
					on:dragenter={() => {
						if (draggedId && draggedId !== widget.id) show(moved(draggedId, position));
					}}
					on:dragover={(event) => {
						if (draggedId) event.preventDefault();
					}}
					on:drop|preventDefault
				>
					<HomeWidget
						{widget}
						added={!opened.has(widget.id)}
						onRemove={() => save(widgets.filter((item) => item.id !== widget.id))}
						onEarlier={position > 0 ? () => save(moved(widget.id, position - 1)) : undefined}
						onLater={position < widgets.length - 1
							? () => save(moved(widget.id, position + 1))
							: undefined}
						onDrag={(dragging) => {
							draggedId = dragging ? widget.id : null;
							if (!dragging) save(widgets);
						}}
					/>
					<!-- A page in a frame would swallow the drag. Only now do tiles show where they end. -->
					{#if draggedId || resizingId}<div
							class="absolute inset-0 rounded-2xl border border-base-100/50 dark:border-base-800/40"
						></div>{/if}
					<button
						type="button"
						class="resize-handle absolute end-0 bottom-0 flex size-5 cursor-nwse-resize touch-none items-end justify-end p-1.5 text-base-300 transition hover:text-base-500 rtl:cursor-nesw-resize dark:text-base-600 dark:hover:text-base-400"
						class:shown={resizingId === widget.id}
						aria-label={$i18n.t('Resize')}
						aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown"
						on:pointerdown={(event) => onResizeStart(event, widget)}
						on:keydown={(event) => onResizeKeydown(event, widget)}
					>
						<span
							class="size-2 shrink-0 rounded-ee-[0.5rem] border-e-[1.5px] border-b-[1.5px] border-current"
						></span>
					</button>
				</li>
			{/each}
		</ul>
	</div>
{/if}

<style>
	/* Touch has no hover, so it always shows the handle. */
	@media (hover: hover) {
		.resize-handle {
			opacity: 0;
		}
		li:hover .resize-handle,
		.resize-handle:focus-visible,
		.resize-handle.shown {
			opacity: 1;
		}
	}
</style>
