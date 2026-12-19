<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';

	import Modal from '$lib/components/common/Modal.svelte';
	import SettingsSelect from '$lib/components/common/SettingsSelect.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	/** Picks a file from one of the machines. */
	export let show = false;
	export let machines: { id: string; name?: string }[];
	export let onPick: (file: { machine_id: string; path: string; name: string }) => void;

	const i18n: typeof i18nType = getContext('i18n');

	// Start on the machine new chats use.
	let machineId = (machines.find(({ id }) => id === localStorage.selectedMachineId) ?? machines[0])
		.id;
</script>

<Modal bind:show ariaLabel={$i18n.t('From a machine')} size="md">
	<div class="px-2 py-4">
		<div class="mb-3 flex items-center justify-between gap-2 px-2 text-sm">
			<span class="flex-1">{$i18n.t('From a machine')}</span>
			{#if machines.length > 1}
				<SettingsSelect
					bind:value={machineId}
					ariaLabel={$i18n.t('Machine')}
					className="min-w-0 max-w-[50%]"
				>
					{#each machines as machine (machine.id)}
						<option value={machine.id}>{machine.name || $i18n.t('Machine')}</option>
					{/each}
				</SettingsSelect>
			{/if}
			<button
				type="button"
				aria-label={$i18n.t('Close')}
				class="text-base-500 hover:text-base-900 dark:hover:text-base-100"
				on:click={() => (show = false)}><XMark className="size-4" /></button
			>
		</div>
		<div class="h-[60dvh] min-h-0">
			{#await import('$lib/components/chat/FileNav.svelte') then { default: FileNav }}
				{#key machineId}
					<FileNav
						{machineId}
						manageFileRequests={false}
						showTerminalDock={false}
						onOpenFile={(path) => {
							show = false;
							onPick({ machine_id: machineId, path, name: path.split('/').pop() ?? path });
						}}
					/>
				{/key}
			{/await}
		</div>
	</div>
</Modal>
