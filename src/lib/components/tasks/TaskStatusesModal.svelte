<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { updateFolderById } from '$lib/apis/folders';
	import { selectedFolder } from '$lib/stores';
	import { markFolderChatsDirty, updateFolderDetails } from '$lib/stores/folderStates';
	import {
		customStatuses,
		groupedStatusDefs,
		statusDefs,
		type StatusEntry
	} from '$lib/utils/folders';
	import { taskStatuses } from '$lib/utils/tasks';
	import FolderStatusesModal from '$lib/components/chat/Placeholder/FolderStatusesModal.svelte';

	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	// A folder's statuses, edited from a task view; the folder page saves its own.
	export let show = false;
	export let folderId: string;
	// The folder's meta.statuses, as the task view knows them.
	export let statuses: unknown;
	export let onSaved: (statuses: unknown[]) => void = () => {};

	const t = (key: string) => $i18n.t(key);

	// A folder without statuses starts from the ones its tasks use, as on the folder page.
	$: seed = customStatuses({ statuses }).length
		? groupedStatusDefs({ statuses }, t)
		: [
				...taskStatuses(statuses, t).map((item) => ({ ...item, custom: true })),
				statusDefs(null, t)[0]
			];

	const save = async (next: StatusEntry[]) => {
		const updated = await updateFolderById(getAccessToken(), folderId, {
			meta: { statuses: next }
		});
		if (!updated) return;
		updateFolderDetails(folderId, updated);
		selectedFolder.update((current) =>
			current?.id === folderId ? { ...current, ...updated } : current
		);
		markFolderChatsDirty(folderId);
		onSaved(updated.meta?.statuses ?? []);
	};
</script>

<FolderStatusesModal bind:show statuses={seed} onSave={save} />
