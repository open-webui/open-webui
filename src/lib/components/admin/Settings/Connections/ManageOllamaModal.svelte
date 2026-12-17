<script lang="ts">
	import { getContext } from 'svelte';
	const i18n: any = getContext('i18n');

	import Modal from '$lib/components/common/Modal.svelte';
	import ManageOllama from '../Models/Manage/ManageOllama.svelte';

	export let show = false;
	export let urlIdx: number | null = null;
</script>

<Modal
	ariaLabel={$i18n.t('Manage Ollama')}
	size="xl"
	bind:show
	className="bg-base-0 dark:bg-base-900 rounded-3xl overflow-hidden"
>
	<ManageOllama {urlIdx} onClose={() => (show = false)}>
		<h1 slot="header" class="px-4 pb-2 pt-3 text-sm font-medium dark:text-base-100">
			{$i18n.t('Manage Ollama')}
		</h1>
	</ManageOllama>
</Modal>
