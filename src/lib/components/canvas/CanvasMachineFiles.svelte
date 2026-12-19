<script lang="ts">
	import type i18nType from '$lib/i18n';
	import { getContext } from 'svelte';

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	/** Picks one of this machine's files. */
	export let machine: { id: string; name?: string };
	export let onPick: (file: { machine_id: string; path: string; name: string }) => void;
	export let onClose: () => void;

	const i18n: typeof i18nType = getContext('i18n');

	$: name = machine.name || $i18n.t('Machine');

	let show = true;
	$: if (!show) onClose();
</script>

<Modal bind:show ariaLabel={name} size="md">
	<div class="px-2 py-4">
		<div class="mb-3 flex items-center justify-between gap-2 px-2 text-sm">
			<span class="flex-1 truncate" dir="auto">{name}</span>
			<button
				type="button"
				aria-label={$i18n.t('Close')}
				class="text-base-500 hover:text-base-900 dark:hover:text-base-100"
				on:click={() => (show = false)}><XMark className="size-4" /></button
			>
		</div>
		<div class="h-[60dvh] min-h-0">
			{#await import('$lib/components/chat/FileNav.svelte') then { default: FileNav }}
				<FileNav
					machineId={machine.id}
					manageFileRequests={false}
					showTerminalDock={false}
					onOpenFile={(path) => {
						show = false;
						onPick({ machine_id: machine.id, path, name: path.split('/').pop() ?? path });
					}}
				/>
			{/await}
		</div>
	</div>
</Modal>
