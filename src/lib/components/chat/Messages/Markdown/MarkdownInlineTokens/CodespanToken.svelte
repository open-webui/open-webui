<script lang="ts">
	import { copyToClipboard } from '$lib/utils';
	import { toast } from 'svelte-sonner';

	import { getContext } from 'svelte';

	import { settings } from '$lib/stores';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	export let token;
	export let done = true;
	export let onOpenPath: ((path: string) => void) | null = null;

	const activate = () => {
		if (onOpenPath) return onOpenPath(token.text);
		copyToClipboard(token.text);
		toast.success($i18n.t('Copied to clipboard'));
	};
</script>

<!-- svelte-ignore a11y-no-noninteractive-element-to-interactive-role -->
<code
	role="button"
	tabindex="0"
	class="codespan cursor-pointer {!done && ($settings?.chatFadeStreamingText ?? true)
		? 'fade-in-token'
		: ''}"
	title={onOpenPath ? $i18n.t('Open') : undefined}
	on:click={activate}
	on:keydown={(event) => {
		if (event.key === 'Enter' || event.key === ' ') {
			event.preventDefault();
			activate();
		}
	}}>{token.text}</code
>
