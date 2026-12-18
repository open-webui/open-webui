<script>
	import { getAccessToken } from '$lib/stores/session';
	import { toast } from 'svelte-sonner';
	import { onMount, getContext } from 'svelte';
	import { page } from '$app/stores';

	const i18n = getContext('i18n');

	import { deleteGroupById, updateGroupById } from '$lib/apis/groups';

	/** @type {import('../Groups.svelte').GroupListItem[]} */
	export let groups = [];
	/** @type {() => Promise<void>} */
	export let onDeleted;
	export let open = false;
	export let draggable = false;
	/** @type {(event: DragEvent) => void} */
	export let onDragStart = () => {};
	export let onDragEnd = () => {};
	import EditGroupModal from './EditGroupModal.svelte';

	export let group = {
		id: '',
		name: 'Admins',
		path: 'Admins',
		description: '',
		permissions: {},
		user_ids: [1, 2, 3],
		member_count: 0
	};
	export let defaultPermissions = {};

	export let setGroups = () => {};
	/** @type {(group: any) => void} */
	export let updateGroup = () => {};

	let showEdit = false;

	/** @param {any} _group */
	const updateHandler = async (_group) => {
		const res = await updateGroupById(getAccessToken(), group.id, _group).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Group updated successfully'));
			await setGroups();
		}
		return !!res;
	};

	const deleteHandler = async () => {
		const res = await deleteGroupById(getAccessToken(), group.id).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success($i18n.t('Group deleted successfully'));
			await onDeleted();
		}
		return !!res;
	};

	// The table row opens the editor too.
	export const edit = () => (showEdit = true);

	onMount(() => {
		const groupId = $page.url.searchParams.get('id');
		if (open || (groupId && groupId === group.id)) {
			showEdit = true;
		}
	});
</script>

<EditGroupModal
	bind:show={showEdit}
	edit
	{group}
	{groups}
	{defaultPermissions}
	tabs={['general', 'permissions', 'users', 'preview']}
	onSubmit={updateHandler}
	onDelete={deleteHandler}
	onMemberChange={updateGroup}
/>

<!-- The name cell of the Groups table; the row's other cells show members and permissions. -->
<button
	type="button"
	data-focus-row={group.id}
	class="group flex min-w-0 cursor-pointer items-center gap-2 px-1.5 text-start"
	{draggable}
	on:dragstart={onDragStart}
	on:dragend={onDragEnd}
	title={group.path}
	on:click|stopPropagation={edit}
>
	<span class="line-clamp-1 text-base-900 group-hover:underline dark:text-base-0">{group.name}</span
	>
	{#if group?.description}
		<span class="hidden min-w-0 truncate sm:block">{group.description}</span>
	{/if}
</button>
