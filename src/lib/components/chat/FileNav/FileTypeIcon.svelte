<script lang="ts">
	import Icon from './Icon.svelte';
	import { fileIconName } from './fileIcon';

	export let name = '';
	export let type = 'file';
	export let strokeWidth = 1.4;
	let className = 'size-3.5';
	export { className as class };

	$: iconName = fileIconName(name, type);
	$: tone =
		type === 'directory' ? 'text-base-500 dark:text-base-400' : 'text-base-400 dark:text-base-500';
</script>

<Icon name={iconName} {strokeWidth} class={`${className} ${tone}`} />
