<script lang="ts">
	import { settings } from '$lib/stores';

	export let token;
	export let done = true;

	let raw = '';
	let previousRaw = '';
	let stablePrefix = '';
	let animatedSuffix = '';

	const updateText = (nextRaw: string) => {
		if (nextRaw === raw) return;

		if (nextRaw.startsWith(previousRaw)) {
			stablePrefix = previousRaw;
			animatedSuffix = nextRaw.slice(previousRaw.length);
		} else {
			// Text shrank or was rewritten: render it plainly without duplicating or dropping characters.
			stablePrefix = nextRaw;
			animatedSuffix = '';
		}

		previousRaw = nextRaw;
		raw = nextRaw;
	};

	$: updateText(token?.raw ?? '');
</script>

{#if done || !($settings?.chatFadeStreamingText ?? true)}
	{raw}
{:else}
	{stablePrefix}{#if animatedSuffix}{#key animatedSuffix}<span class="fade-in-token"
				>{animatedSuffix}</span
			>{/key}{/if}
{/if}
