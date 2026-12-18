<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { addTeamMembers } from '$lib/apis/teams';

	import Modal from '$lib/components/common/Modal.svelte';
	import XMark from '$lib/components/layout/Sidebar/icons/XMark.svelte';
	import MemberSelector from '$lib/components/workspace/common/MemberSelector.svelte';

	const i18n = getContext<any>('i18n');

	export let show = false;
	export let teamId: string;
	// Current members, so the picker leaves them out.
	export let memberIds: string[] = [];
	export let onAdded: () => void = () => {};

	let userIds: string[] = [];
	let loading = false;

	const submitHandler = async () => {
		if (userIds.length === 0) return;
		loading = true;
		const res = await addTeamMembers(getAccessToken(), teamId, userIds).catch((error) => {
			toast.error(`${error}`);
			return null;
		});
		loading = false;
		if (res) {
			show = false;
			userIds = [];
			onAdded();
		}
	};
</script>

<Modal ariaLabel={$i18n.t('Add Members')} size="sm" bind:show>
	<div>
		<div class="flex justify-between dark:text-base-100 px-4 pt-3 mb-1">
			<div class="self-center text-sm font-medium">{$i18n.t('Add Members')}</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				on:click={() => (show = false)}
			>
				<XMark className={'size-4'} />
			</button>
		</div>

		<form
			class="flex flex-col w-full px-3 pb-3 dark:text-base-200"
			on:submit|preventDefault={submitHandler}
		>
			<div class="flex flex-col w-full h-full pb-2">
				<MemberSelector
					bind:userIds
					includeGroups={false}
					includeSessionUser={false}
					accessGrants={memberIds.map((id) => ({ principal_type: 'user', principal_id: id }))}
				/>
			</div>

			<div class="flex justify-end pt-2 text-sm font-normal gap-1.5">
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0"
					type="submit"
					disabled={loading || userIds.length === 0}
				>
					{$i18n.t('Add')}
				</button>
			</div>
		</form>
	</div>
</Modal>
