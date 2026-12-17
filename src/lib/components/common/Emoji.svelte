<script>
	import { WEBUI_BASE_URL } from '$lib/constants';
	import { shortCodesToEmojis } from '$lib/stores';
	import { getNativeEmojiUrl } from '$lib/utils';

	export let shortCode;
	export let className = 'size-4';

	$: name = $shortCodesToEmojis[shortCode];
	$: native = name
		? getNativeEmojiUrl(String.fromCodePoint(...name.split('-').map((c) => parseInt(c, 16))))
		: null;
	$: src = native ?? (name ? `${WEBUI_BASE_URL}/assets/emojis/${name.toLowerCase()}.svg` : null);
</script>

{#if src}
	<!-- Native art sits smaller than Twemoji's in the same box, so it gets one scale step. -->
	<img
		{src}
		alt={shortCode}
		class="{className} object-contain {native ? 'scale-110' : ''}"
		loading="lazy"
	/>
{:else}
	<div>
		{shortCode}
	</div>
{/if}
