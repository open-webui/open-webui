<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext, tick } from 'svelte';

	import { announce } from '$lib/utils/announce';
	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	const i18n: typeof i18nType = getContext('i18n');

	export let id: string;
	export let name = '';
	export let index: number;
	export let count: number;
	export let className = '';
	export let onMove: (direction: number) => void;

	let show = false;

	const move = async (direction: number) => {
		show = false;
		onMove(direction);
		await tick();
		document.getElementById(id)?.focus();
		announce($i18n.t('Moved {{name}}', { name }));
	};
</script>

<Dropdown bind:show align="start">
	<Tooltip content={$i18n.t('Drag to reorder')}>
		<button
			{id}
			type="button"
			class={className}
			aria-label={`${$i18n.t('Reorder')} ${name}`.trim()}
			on:pointerdown
			on:pointerup
		>
			<slot />
		</button>
	</Tooltip>
	<div slot="content">
		<DropdownMenu className="min-w-36">
			<button
				type="button"
				class="disabled:opacity-40"
				disabled={index === 0}
				on:click={() => move(-1)}>{$i18n.t('Move up')}</button
			>
			<button
				type="button"
				class="disabled:opacity-40"
				disabled={index === count - 1}
				on:click={() => move(1)}>{$i18n.t('Move down')}</button
			>
		</DropdownMenu>
	</div>
</Dropdown>
