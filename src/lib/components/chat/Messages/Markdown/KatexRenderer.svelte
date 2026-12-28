<script lang="ts">
	import type { renderToString as katexRenderToString } from 'katex';
	import { onMount, getContext } from 'svelte';
	import { copyToClipboard } from '$lib/utils';
	import { loadKatexRenderer, loadKatexStylesheet, renderKatexHtml } from '$lib/utils/katex';
	import { toast } from 'svelte-sonner';

	const i18n = getContext('i18n');

	export let content: string;
	export let displayMode: boolean = false;

	let renderToString: typeof katexRenderToString | null = null;
	let renderedHTML: string = '';

	$: if (renderToString) {
		renderedHTML = renderKatexHtml(renderToString, content ?? '', displayMode);
	}

	const copyEquation = () => {
		copyToClipboard(content);
		toast.success($i18n.t('Copied to clipboard'));
	};

	onMount(() => {
		// Fallback for non-chat documents: Markdown preloads this before renderer mount.
		void loadKatexStylesheet().catch(() => {});

		let destroyed = false;
		loadKatexRenderer()
			.then((renderer) => {
				if (!destroyed) renderToString = renderer;
			})
			.catch(() => {});

		return () => {
			destroyed = true;
		};
	});
</script>

{#if renderToString && renderedHTML}
	<svelte:element
		this={displayMode ? 'div' : 'span'}
		role="button"
		tabindex="0"
		class="cursor-pointer"
		data-latex={content}
		data-display={displayMode ? 'true' : 'false'}
		aria-label={content}
		on:click={copyEquation}
		on:keydown={(event: KeyboardEvent) => {
			if (event.key === 'Enter' || event.key === ' ') {
				event.preventDefault();
				copyEquation();
			}
		}}
	>
		{@html renderedHTML}
	</svelte:element>
{/if}
