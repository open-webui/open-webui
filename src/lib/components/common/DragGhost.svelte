<script lang="ts">
	import { onDestroy, onMount } from 'svelte';

	export let x;
	export let y;

	let popupElement = null;

	onMount(() => {
		document.body.appendChild(popupElement);
		document.body.style.overflow = 'hidden';
	});

	onDestroy(() => {
		if (popupElement && popupElement.parentNode) {
			try {
				popupElement.parentNode.removeChild(popupElement);
			} catch (err) {
				console.warn('Failed to remove popupElement:', err);
			}
		}

		document.body.style.overflow = 'unset';
	});
</script>

<!-- svelte-ignore a11y-click-events-have-key-events -->
<!-- svelte-ignore a11y-no-static-element-interactions -->

<div
	bind:this={popupElement}
	class="fixed top-0 left-0 w-screen h-[100dvh] z-[99999] touch-none pointer-events-none"
>
	<div
		class=" absolute top-0 left-0 text-white z-99999 will-change-transform"
		style="transform: translate3d({x + 10}px, {y + 10}px, 0);"
	>
		<slot></slot>
	</div>
</div>
