<script lang="ts">
	import { v4 as uuidv4 } from 'uuid';
	import { getContext, onDestroy, onMount, tick } from 'svelte';
	import type { Readable } from 'svelte/store';
	import { cssRules, sanitizeDocument } from '$lib/utils';
	import { clampDocumentTargetPage } from '$lib/utils/documentPreview';

	import Spinner from './Spinner.svelte';
	import { wordAnchors } from '$lib/utils/comments/wordAnchors';
	import { highlightRange, commentPin } from '$lib/utils/comments/highlights';
	import type { FileComment } from '$lib/utils/comments/types';

	type I18n = {
		t: (key: string, values?: Record<string, unknown>) => string;
	};

	const i18n = getContext<Readable<I18n>>('i18n');

	export let data: ArrayBuffer | null = null;
	export let className = '';
	export let targetPage: number | null = null;
	export let reviewComments: FileComment[] | null = null;
	export let selectedComment: FileComment | null = null;
	export let onCommentSelect: ((id: string) => void) | null = null;
	export let onLocationResult: ((found: boolean) => void) | null = null;
	let anchors = new Map<string, Range>();
	let lastSelected: FileComment | null = null;
	let renderedData: ArrayBuffer | null = null;
	export let onAnchors: ((ids: string[]) => void) | null = null;
	const updateCommentMarkers = () => {
		if (!containerEl || !reviewComments) return;
		containerEl.querySelector('.word-comment-layer')?.remove();
		const layer = document.createElement('div');
		layer.className = 'word-comment-layer';
		Object.assign(layer.style, {
			position: 'absolute',
			inset: '0',
			pointerEvents: 'none',
			zIndex: '2'
		});
		const base = containerEl.getBoundingClientRect();
		for (const [id, range] of anchors) {
			const rect =
				range.getClientRects()[0] ?? range.startContainer.parentElement?.getBoundingClientRect();
			if (!rect) continue;
			if (highlightRange(containerEl, layer, range, `word:${id}`, `${$i18n.t('Comment')} ${id}`))
				continue;
			const button = commentPin(`word:${id}`, `${$i18n.t('Comment')} ${id}`);
			button.dataset.wordComment = id;
			button.style.top = `${rect.top - base.top}px`;
			button.style.left = `${Math.max(0, rect.left - base.left - 24)}px`;
			button.onclick = () => onCommentSelect?.(id);
			layer.appendChild(button);
		}
		const location = selectedComment?.location;
		if (location?.kind === 'word') {
			const range = anchors.get(location.anchor);
			onLocationResult?.(!!range);
			if (range) {
				const rects = Array.from(range.getClientRects());
				if (!rects.length && range.startContainer.parentElement)
					rects.push(range.startContainer.parentElement.getBoundingClientRect());
				for (const rect of rects) {
					const highlight = document.createElement('div');
					highlight.dataset.wordSelection = location.anchor;
					Object.assign(highlight.style, {
						position: 'absolute',
						top: `${rect.top - base.top}px`,
						left: `${rect.left - base.left}px`,
						width: `${Math.max(2, rect.width)}px`,
						height: `${rect.height}px`,
						background: 'rgba(250,204,21,.3)',
						outline: '1px solid #2563eb'
					});
					layer.appendChild(highlight);
				}
			}
		}
		containerEl.appendChild(layer);
		if (selectedComment !== lastSelected) {
			lastSelected = selectedComment;
			layer.querySelector('[data-word-selection]')?.scrollIntoView({ block: 'center' });
		}
	};

	let outerContainer: HTMLDivElement;
	let containerEl: HTMLDivElement;
	let fallbackHtml = '';
	let error = false;
	let loading = false;
	let renderId = 0;
	let mounted = false;
	let fitScale = 1;
	let zoomLevel = 1;
	let resizeObserver: ResizeObserver | null = null;

	const SAFE_LINK_SCHEMES = ['http:', 'https:', 'mailto:', 'tel:'];

	$: docxScale = Math.max(0.25, fitScale * zoomLevel);

	const clearPreview = () => {
		if (containerEl) containerEl.innerHTML = '';
		anchors.clear();
		fallbackHtml = '';
		error = false;
	};

	const updateFitScale = () => {
		const page = containerEl?.querySelector('section.docx') as HTMLElement | null;
		if (!outerContainer || !page) {
			fitScale = 1;
			return;
		}

		const computedWidth = parseFloat(getComputedStyle(page).width);
		const pageWidth = Number.isFinite(computedWidth)
			? computedWidth
			: page.getBoundingClientRect().width / docxScale;
		const availableWidth = Math.max(320, outerContainer.clientWidth - 32);
		fitScale = Math.min(1, availableWidth / pageWidth);
	};

	const zoomIn = () => {
		zoomLevel = Math.min(4, zoomLevel * 1.25);
	};

	const zoomOut = () => {
		zoomLevel = Math.max(0.25, zoomLevel * 0.8);
	};

	const handleWheel = (e: WheelEvent) => {
		if (!e.ctrlKey && !e.metaKey) return;
		if (!outerContainer) return;

		e.preventDefault();

		const oldScale = docxScale;
		const rect = outerContainer.getBoundingClientRect();
		const pointerX = e.clientX - rect.left + outerContainer.scrollLeft;
		const pointerY = e.clientY - rect.top + outerContainer.scrollTop;
		const factor = Math.exp(-e.deltaY * 0.002);

		zoomLevel = Math.max(0.25, Math.min(4, zoomLevel * factor));

		void tick().then(() => {
			const ratio = docxScale / oldScale;
			outerContainer.scrollLeft = pointerX * ratio - (e.clientX - rect.left);
			outerContainer.scrollTop = pointerY * ratio - (e.clientY - rect.top);
		});
	};

	export const resetView = () => {
		zoomLevel = 1;
		updateFitScale();
	};

	const scrollToTargetPage = async () => {
		if (!containerEl) return;
		const pages = containerEl.querySelectorAll('section.docx');
		const page = clampDocumentTargetPage(targetPage, pages.length);
		if (!page) return;

		await tick();
		(pages[page - 1] as HTMLElement | undefined)?.scrollIntoView({ block: 'start' });
	};

	const isSafeLinkTarget = (href: string) => {
		if (!href.trim()) return false;

		try {
			return SAFE_LINK_SCHEMES.includes(new URL(href, document.baseURI).protocol);
		} catch {
			return false;
		}
	};

	const stripUnsafeLinkTargets = () => {
		containerEl.querySelectorAll('a[href]').forEach((link) => {
			if (!isSafeLinkTarget(link.getAttribute('href') ?? '')) {
				link.removeAttribute('href');
			}
		});
	};

	const renderDocx = async (arrayBuffer: ArrayBuffer | null) => {
		renderedData = arrayBuffer;
		const currentRender = ++renderId;
		clearPreview();
		zoomLevel = 1;

		if (!arrayBuffer || !containerEl) return;

		loading = true;
		await tick();

		try {
			const { renderAsync } = await import('docx-preview');
			const body = document.createElement('div');

			if (currentRender !== renderId) return;

			await renderAsync(arrayBuffer.slice(0), body, body, {
				renderComments: reviewComments !== null,
				breakPages: true,
				className: 'docx',
				ignoreFonts: true,
				ignoreLastRenderedPageBreak: false,
				inWrapper: true,
				// the renderer would otherwise inline a document-supplied HTML part into a same-origin frame
				renderAltChunks: false,
				renderEndnotes: true,
				renderFooters: true,
				renderFootnotes: true,
				renderHeaders: true,
				useBase64URL: true
			});
			if (currentRender !== renderId) return;
			// Equal sheets of two files clash in Chromium, and rules in a nested scope get out in Safari.
			const scopeClass = `docx-${uuidv4()}`;
			body.classList.add(scopeClass);
			for (const style of body.querySelectorAll('style')) {
				const css = cssRules(style.textContent).filter((rule) => !rule.includes('@scope'));
				style.textContent = `@scope (.${scopeClass}) {:where(:scope) {${css.join('')}}}`;
			}
			containerEl.replaceChildren(body);
			// The shared panel replaces the renderer's hover popovers and global highlight.
			if (reviewComments) {
				containerEl
					.querySelectorAll('.docx-comment-ref,.docx-comment-popover')
					.forEach((el) => el.remove());
				anchors = wordAnchors(containerEl);
				onAnchors?.([...anchors.keys()].map((id) => `word:${id}`));
				(globalThis.CSS as typeof CSS & { highlights?: Map<string, unknown> }).highlights?.delete(
					'docx-comments'
				);
			}
			stripUnsafeLinkTargets();
			await tick();
			updateFitScale();
			await scrollToTargetPage();
			updateCommentMarkers();
		} catch (e) {
			console.error('Error rendering DOCX preview:', e);
			onLocationResult?.(false);

			try {
				const { docxToHtml } = await import('$lib/utils/docxToHtml');
				if (currentRender !== renderId) return;
				fallbackHtml = sanitizeDocument(await docxToHtml(arrayBuffer.slice(0)));
			} catch (fallbackError) {
				console.error('Error rendering DOCX fallback:', fallbackError);
				error = true;
			}
		} finally {
			if (currentRender === renderId) loading = false;
		}
	};

	$: if (mounted && data !== renderedData) void renderDocx(data);

	$: if (!loading && targetPage && !fallbackHtml) {
		void scrollToTargetPage();
	}

	onMount(() => {
		mounted = true;
		void tick().then(() => {
			if (!outerContainer) return;
			resizeObserver = new ResizeObserver(() => {
				updateFitScale();
				void tick().then(updateCommentMarkers);
			});
			resizeObserver.observe(outerContainer);
			updateFitScale();
		});
	});

	$: if (!loading && selectedComment) void tick().then(updateCommentMarkers);
	$: if (docxScale && !loading) void tick().then(updateCommentMarkers);

	onDestroy(() => {
		renderId += 1;
		resizeObserver?.disconnect();
		clearPreview();
	});
</script>

<div
	class="relative min-h-full bg-transparent [&_.docx-wrapper]:flex [&_.docx-wrapper]:flex-col [&_.docx-wrapper]:items-center [&_.docx-wrapper]:!bg-transparent [&_.docx-wrapper]:pt-4 [&_.docx-wrapper]:pb-14 [&_.docx-wrapper>section.docx]:!mx-auto [&_.docx-wrapper>section.docx]:!mt-0 [&_.docx-wrapper>section.docx]:!mb-1 [&_.docx-wrapper>section.docx]:!bg-base-0 [&_.docx-wrapper>section.docx]:!shadow-[0_1px_4px_rgba(0,0,0,0.18)] [&_.docx-wrapper>section.docx]:[zoom:var(--docx-scale)] {className}"
	style="--docx-scale: {docxScale};"
>
	<div class="sr-only" aria-live="polite" aria-atomic="true">
		{error ? $i18n.t('Failed to load DOCX file. Please try downloading it instead.') : ''}
	</div>

	{#if loading}
		<div class="absolute inset-0 flex items-center justify-center bg-base-0/70 dark:bg-base-950/60">
			<Spinner className="size-4" />
		</div>
	{/if}

	{#if error}
		<div
			class="absolute inset-0 flex items-center justify-center p-4 text-center text-sm text-red-500"
		>
			{$i18n.t('Failed to load DOCX file. Please try downloading it instead.')}
		</div>
	{:else if fallbackHtml}
		<div bind:this={outerContainer} class="h-full overflow-auto overscroll-contain contain-paint">
			<div
				class="max-w-[51rem] min-h-[66rem] my-4 mx-auto py-14 px-16 bg-base-0 text-base-900 shadow rounded-sm font-[Calibri,Arial,sans-serif] text-base leading-[1.45] [&_.docx-title]:m-0 [&_.docx-title]:mb-4 [&_.docx-title]:text-3xl [&_.docx-title]:leading-[1.2] [&_.docx-subtitle]:mt-[-0.5rem] [&_.docx-subtitle]:mb-5 [&_.docx-subtitle]:text-xl [&_.docx-subtitle]:text-base-500 [&_.docx-caption]:text-center [&_.docx-caption]:text-sm [&_.docx-caption]:text-base-500 [&_p]:mt-0 [&_p]:mb-[0.65rem] [&_img]:block [&_img]:max-w-full [&_img]:h-auto [&_img]:my-3 [&_img]:mx-auto [&_table]:w-full [&_table]:my-3 [&_table]:border-collapse [&_table]:font-[Calibri,Arial,sans-serif] [&_table]:text-[0.95rem] [&_td]:border [&_td]:border-base-300/70 [&_td]:px-2 [&_td]:py-1.5 [&_td]:align-top [&_th]:border [&_th]:border-base-300/70 [&_th]:px-2 [&_th]:py-1.5 [&_th]:align-top [&_blockquote]:my-4 [&_blockquote]:border-l-[3px] [&_blockquote]:border-base-300 [&_blockquote]:pl-4 [&_blockquote]:text-base-700"
			>
				<!-- eslint-disable-next-line svelte/no-at-html-tags -->
				{@html fallbackHtml}
			</div>
		</div>
	{:else}
		<div
			bind:this={outerContainer}
			class="h-full overflow-auto overscroll-contain contain-paint"
			on:wheel|nonpassive={handleWheel}
		>
			<div bind:this={containerEl} style="position: relative;"></div>
		</div>
	{/if}

	{#if !loading && !error && data && !fallbackHtml}
		<div
			class="absolute bottom-3 left-1/2 -translate-x-1/2 z-10 flex items-center gap-0.5 rounded-lg bg-base-0/90 dark:bg-base-850/90 backdrop-blur-sm shadow-lg border border-base-200/60 dark:border-base-700/60 px-1 py-0.5"
		>
			<button
				type="button"
				class="shrink-0 min-w-7 h-7 inline-flex items-center justify-center p-1.5 rounded-md hover:bg-base-100 dark:hover:bg-base-800 transition text-base-500 dark:text-base-400"
				on:click={zoomOut}
				aria-label={$i18n.t('Zoom out')}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-3.5"
				>
					<path
						fill-rule="evenodd"
						d="M4 10a.75.75 0 0 1 .75-.75h10.5a.75.75 0 0 1 0 1.5H4.75A.75.75 0 0 1 4 10Z"
						clip-rule="evenodd"
					/>
				</svg>
			</button>
			<button
				type="button"
				class="shrink-0 min-w-12 h-7 px-1.5 py-1 text-center text-[0.6875rem] font-normal text-base-500 dark:text-base-400 rounded-md hover:bg-base-100 dark:hover:bg-base-800 transition tabular-nums"
				on:click={resetView}
				aria-label={`${$i18n.t('Reset zoom')}: ${Math.round(zoomLevel * 100)}%`}
			>
				{Math.round(zoomLevel * 100)}%
			</button>
			<button
				type="button"
				class="shrink-0 min-w-7 h-7 inline-flex items-center justify-center p-1.5 rounded-md hover:bg-base-100 dark:hover:bg-base-800 transition text-base-500 dark:text-base-400"
				on:click={zoomIn}
				aria-label={$i18n.t('Zoom in')}
			>
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="size-3.5"
				>
					<path
						d="M10.75 4.75a.75.75 0 0 0-1.5 0v4.5h-4.5a.75.75 0 0 0 0 1.5h4.5v4.5a.75.75 0 0 0 1.5 0v-4.5h4.5a.75.75 0 0 0 0-1.5h-4.5v-4.5Z"
					/>
				</svg>
			</button>
			<slot name="toolbar" />
		</div>
	{/if}
</div>
