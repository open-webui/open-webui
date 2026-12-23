<script lang="ts">
	import { sanitizeSvg, scopedHtml } from '$lib/utils';

	export let svg: string;
	export let alt = '';

	// An image keeps its own fonts and animations.
	$: isImage = /@font-face|keyframes/i.test(svg);
	$: source = svg.replace(/<svg(?![^>]*\sxmlns=)/, '<svg xmlns="http://www.w3.org/2000/svg"');
</script>

{#if isImage}
	<img
		src={`data:image/svg+xml,${encodeURIComponent(source)}`}
		{alt}
		class="min-w-0 object-contain"
		draggable="false"
	/>
{:else}
	<div class="contents" use:scopedHtml={sanitizeSvg(svg)}></div>
{/if}
