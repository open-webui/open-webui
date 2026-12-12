<script lang="ts">
	import { onDestroy, onMount, tick } from 'svelte';
	import pdfWorkerUrl from 'pdfjs-dist/legacy/build/pdf.worker.mjs?url';
	import Spinner from './Spinner.svelte';
	import PDFViewer from './PDFViewer.svelte';
	import type { FileComment, CommentResult } from '$lib/utils/comments/types';
	import type { TextQuoteSelector } from '$lib/utils/comments/highlights';

	export let data: ArrayBuffer | Uint8Array | null = null;
	export let currentSlide = 0;
	export let className = '';
	export let targetPage: number | null = null;
	export let singlePage = false;
	export let itemLabel = 'Page';
	export let listLabel = 'Pages';
	export let onComments: ((result: CommentResult) => void) | null = null;
	export let onCommentsError: (() => void) | null = null;
	export let onCommentSelect: ((comment: FileComment) => void) | null = null;
	export let selectedComment: FileComment | null = null;
	export let sourceComments: FileComment[] | null = null;
	export let highlightQuotes: TextQuoteSelector[] | null = null;
	export let onQuoteHover: ((index: number | null, rect: DOMRect | null) => void) | null = null;
	export let onAnchors: ((ids: string[]) => void) | null = null;

	type PdfDocument = import('pdfjs-dist').PDFDocumentProxy;

	let rootEl: HTMLDivElement;
	let pdfViewerRef: PDFViewer;
	let viewerData: ArrayBuffer | Uint8Array | null = null;
	let loadedData: ArrayBuffer | Uint8Array | null = null;
	let pageTarget: number | null = null;
	let thumbsLoading = false;
	let thumbnails: string[] = [];
	let thumbnailButtons: Array<HTMLButtonElement | undefined> = [];
	let hideThumbs = false;
	let resizeObserver: ResizeObserver | null = null;
	let pdfDoc: PdfDocument | null = null;
	let loadToken = 0;

	$: safePage = Math.min(Math.max(0, currentSlide), Math.max(0, thumbnails.length - 1));

	const copyPdfData = (pdfData: ArrayBuffer | Uint8Array) =>
		pdfData instanceof Uint8Array ? pdfData.slice() : pdfData.slice(0);

	const updateLayout = () => {
		if (rootEl && !rootEl.clientWidth) return;
		hideThumbs = (rootEl?.clientWidth ?? window.innerWidth) < 720;
	};

	const trackThumbnail = (node: HTMLButtonElement, index: number) => {
		thumbnailButtons[index] = node;
		return {
			destroy: () => {
				if (thumbnailButtons[index] === node) thumbnailButtons[index] = undefined;
			}
		};
	};

	const scrollSelectedThumbnailIntoView = () => {
		if (hideThumbs) return;
		thumbnailButtons[safePage]?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	};

	const selectPage = async (index: number) => {
		currentSlide = Math.min(Math.max(0, index), Math.max(0, thumbnails.length - 1));
		pageTarget = currentSlide + 1;
		await tick();
		await pdfViewerRef?.scrollToPage?.(pageTarget);
		scrollSelectedThumbnailIntoView();
	};

	const loadThumbnails = async (pdfData: ArrayBuffer | Uint8Array) => {
		const token = ++loadToken;
		thumbsLoading = true;
		thumbnails = [];

		try {
			const pdfjs = await import('pdfjs-dist/legacy/build/pdf.mjs');
			pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

			pdfDoc?.destroy();
			pdfDoc = await pdfjs.getDocument({ data: pdfData, wasmUrl: '/wasm/' }).promise;

			const rendered: string[] = [];
			for (let i = 1; i <= pdfDoc.numPages; i++) {
				if (token !== loadToken) return;

				const page = await pdfDoc.getPage(i);
				const viewport = page.getViewport({ scale: 0.28 });
				const canvas = document.createElement('canvas');
				canvas.width = viewport.width;
				canvas.height = viewport.height;

				const ctx = canvas.getContext('2d');
				if (!ctx) continue;

				await page.render({ canvas, canvasContext: ctx, viewport }).promise;
				rendered.push(canvas.toDataURL('image/png'));
				page.cleanup();
			}

			if (token === loadToken) thumbnails = rendered;
		} catch (e) {
			console.error('PDF thumbnail render error:', e);
			if (token === loadToken) thumbnails = [];
		} finally {
			if (token === loadToken) thumbsLoading = false;
		}
	};

	$: if (data && data !== loadedData) {
		loadedData = data;
		viewerData = copyPdfData(data);
		void loadThumbnails(copyPdfData(data));
	} else if (!data) {
		loadedData = null;
		viewerData = null;
		thumbnails = [];
	}

	$: if (targetPage) {
		currentSlide = Math.max(0, targetPage - 1);
		pageTarget = targetPage;
	}

	$: if (thumbnails.length > 0) {
		void tick().then(scrollSelectedThumbnailIntoView);
	}

	export const resetView = () => {
		pdfViewerRef?.resetView();
	};

	const handlePageChange = (page: number) => {
		currentSlide = page - 1;
		if (singlePage) pageTarget = page;
		void tick().then(scrollSelectedThumbnailIntoView);
	};

	onMount(() => {
		resizeObserver = new ResizeObserver(updateLayout);
		if (rootEl) resizeObserver.observe(rootEl);
		updateLayout();
	});

	onDestroy(() => {
		loadToken++;
		resizeObserver?.disconnect();
		pdfDoc?.destroy();
	});
</script>

<div
	bind:this={rootEl}
	class="relative grid {hideThumbs
		? 'grid-cols-[minmax(0,1fr)]'
		: 'grid-cols-[144px_minmax(0,1fr)]'} min-h-0 bg-transparent text-base-900 dark:text-base-100 {className}"
>
	<aside
		class={hideThumbs
			? 'hidden'
			: 'thumbnail-sidebar overflow-y-auto px-2 pt-3 pb-16 border-r border-base-50 dark:border-base-850/30 bg-transparent'}
		aria-label={listLabel}
	>
		{#if thumbsLoading && thumbnails.length === 0}
			<div class="flex h-full items-center justify-center">
				<Spinner className="size-4" />
			</div>
		{:else}
			{#each thumbnails as thumbnail, index}
				<button
					use:trackThumbnail={index}
					type="button"
					class="grid grid-cols-[20px_minmax(0,1fr)] items-start gap-2 w-full mb-3 p-0 text-left text-base-900 dark:text-base-100"
					on:click={() => selectPage(index)}
					aria-label="{itemLabel} {index + 1}"
					aria-current={safePage === index ? 'true' : undefined}
				>
					<span
						class="pt-1.5 text-[0.6875rem] font-medium text-right {safePage === index
							? 'text-base-400 dark:text-base-500'
							: 'text-base-300/70 dark:text-base-700'}">{index + 1}</span
					>
					<span
						class="block overflow-hidden rounded-md bg-transparent {safePage === index
							? 'opacity-100'
							: 'opacity-55 hover:opacity-80'}"
					>
						<img
							src={thumbnail}
							alt="{itemLabel} {index + 1} thumbnail"
							class="block w-full h-full object-contain"
							draggable="false"
						/>
					</span>
				</button>
			{/each}
		{/if}
	</aside>

	<section class="min-w-0 min-h-0 overflow-hidden">
		{#if viewerData}
			<PDFViewer
				bind:this={pdfViewerRef}
				data={viewerData}
				targetPage={pageTarget}
				{singlePage}
				{itemLabel}
				onPageChange={handlePageChange}
				{onComments}
				{onCommentsError}
				{onCommentSelect}
				{selectedComment}
				{sourceComments}
				{highlightQuotes}
				{onQuoteHover}
				{onAnchors}
				className="w-full h-full"
			>
				<slot name="toolbar" slot="toolbar" />
			</PDFViewer>
		{:else}
			<div class="flex h-full items-center justify-center">
				<Spinner className="size-5" />
			</div>
		{/if}
	</section>
</div>

<style>
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar {
		scrollbar-color: transparent transparent;
	}

	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:hover,
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:focus,
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:focus-within,
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:active {
		scrollbar-color: color-mix(in oklab, var(--color-base-300) 60%, transparent) transparent;
	}

	:global(:where(html:not(.native-scrollbars)).dark) .thumbnail-sidebar:hover,
	:global(:where(html:not(.native-scrollbars)).dark) .thumbnail-sidebar:focus,
	:global(:where(html:not(.native-scrollbars)).dark) .thumbnail-sidebar:focus-within,
	:global(:where(html:not(.native-scrollbars)).dark) .thumbnail-sidebar:active {
		scrollbar-color: color-mix(in oklab, var(--color-base-700) 60%, transparent) transparent;
	}

	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar::-webkit-scrollbar-thumb {
		visibility: hidden;
	}

	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:hover::-webkit-scrollbar-thumb,
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:focus::-webkit-scrollbar-thumb,
	:global(:where(html:not(.native-scrollbars)))
		.thumbnail-sidebar:focus-within::-webkit-scrollbar-thumb,
	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar:active::-webkit-scrollbar-thumb {
		visibility: visible;
	}

	:global(:where(html:not(.native-scrollbars))) .thumbnail-sidebar::-webkit-scrollbar-corner {
		display: none;
	}
</style>
