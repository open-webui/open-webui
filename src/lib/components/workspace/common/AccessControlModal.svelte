<script lang="ts">
	import { getContext } from 'svelte';
	const i18n = getContext<typeof import('$lib/i18n').default>('i18n');

	import Modal from '$lib/components/common/Modal.svelte';
	import AccessControl from './AccessControl.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	type AccessGrant = {
		id?: string;
		principal_type: 'user' | 'group' | 'team' | 'anyone';
		principal_id: string;
		permission: 'read' | 'write';
	};

	export let show = false;
	export let disabled = false;
	export let accessGrants: AccessGrant[] = [];
	export let accessControl: any = undefined;
	export let accessRoles = ['read'];
	export let labels: Partial<Record<'title' | 'public' | 'private' | 'read' | 'empty', string>> =
		{};

	export let share = true;
	export let sharePublic = true;
	export let shareOpen = false;
	export let shareUsers = true;
	export let allowGroups = true;
	export let allowTeams = true;

	export let onChange: (grants: AccessGrant[]) => void | Promise<void> = () => {};
</script>

<Modal
	ariaLabel={labels.title ?? $i18n.t('Access Control')}
	size="sm"
	bind:show
	className="rounded-2xl bg-base-0 dark:bg-base-900"
>
	<div>
		<div class="flex justify-between dark:text-base-100 px-4 pt-3 pb-2">
			<div class="text-sm font-medium self-center">
				{labels.title ?? $i18n.t('Access Control')}
			</div>
			<button
				aria-label={$i18n.t('Close')}
				class="self-center rounded-lg py-1 text-base-500 transition hover:text-base-700 dark:text-base-400 dark:hover:text-base-200 px-0"
				on:click={() => {
					show = false;
				}}
			>
				<XMark className={'size-4'} />
			</button>
		</div>

		<div class="w-full px-4 pb-3 dark:text-base-0" inert={disabled} aria-busy={disabled}>
			<AccessControl
				bind:accessGrants
				bind:accessControl
				{onChange}
				{accessRoles}
				{labels}
				{share}
				{sharePublic}
				{shareOpen}
				{shareUsers}
				{allowGroups}
				{allowTeams}
			/>
		</div>
	</div>
</Modal>
