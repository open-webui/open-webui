<script lang="ts">
	import { getContext, createEventDispatcher } from 'svelte';

	const i18n = getContext('i18n');
	const dispatch = createEventDispatcher();

	import Dropdown from '$lib/components/common/Dropdown.svelte';
	import DropdownMenu from '$lib/components/common/DropdownMenu.svelte';

	export let onClose: Function = () => {};
	export let devices: any;
	export let zIndex = 9999;

	let show = false;
</script>

<Dropdown
	bind:show
	side="top"
	sideOffset={6}
	{zIndex}
	onOpenChange={(state) => {
		if (state === false) {
			onClose();
		}
	}}
>
	<slot />

	<div slot="content">
		<DropdownMenu className="min-w-[11.25rem] z-[9999] dark:bg-base-900 shadow-xs">
			{#each devices as device}
				<button
					class="flex h-[1.6875rem] w-full items-center gap-2 rounded-xl px-2 text-[0.8125rem] cursor-pointer hover:bg-base-50/40 dark:hover:bg-base-800/40"
					on:click={() => {
						dispatch('change', device.deviceId);
					}}
				>
					<div class="flex items-center">
						<div class=" line-clamp-1">
							{device?.label ?? 'Camera'}
						</div>
					</div>
				</button>
			{/each}
		</DropdownMenu>
	</div>
</Dropdown>
