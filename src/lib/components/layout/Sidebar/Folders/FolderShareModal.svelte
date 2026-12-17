<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';
	const i18n = getContext<Writable<i18nType>>('i18n');

	import Modal from '$lib/components/common/Modal.svelte';
	import AccessControl from '$lib/components/workspace/common/AccessControl.svelte';
	import XMark from '../icons/XMark.svelte';
	import { updateFolderAccessById } from '$lib/apis/folders';
	import { checkMachineAccess } from '$lib/apis/machines';
	import { machines, user } from '$lib/stores';
	import { machineIdOf } from '$lib/utils/machines';
	import {
		loadFolderDetails,
		updateFolderDetails,
		markFolderChatsDirty
	} from '$lib/stores/folderStates';

	type AccessGrant = {
		id?: string;
		principal_type: 'user' | 'group';
		principal_id: string;
		permission: 'read' | 'write';
	};

	export let show = false;
	export let folder: any = null;

	let accessGrants: AccessGrant[] = [];
	let loading = false;
	let shareMode: 'continue' | null = null;

	// Sharing a folder does not share the machine its directory is on.
	$: machineId = machineIdOf(folder?.data) ?? folder?.machine_id;
	$: machineName = ($machines ?? []).find(({ id }) => id === machineId)?.name || $i18n.t('Machine');
	let withoutMachine = 0;
	let accessCheck = 0;
	const checkAccess = async (id: string | undefined, grants: AccessGrant[]) => {
		const check = ++accessCheck;
		const principals = grants.map(({ principal_type, principal_id }) => ({
			principal_type,
			principal_id
		}));
		const missing =
			id && principals.length
				? await checkMachineAccess(getAccessToken(), id, principals).catch(() => [])
				: [];
		if (check === accessCheck) withoutMachine = missing.length;
	};
	$: if (show) checkAccess(machineId, accessGrants);

	// Fetch fresh folder data (with access_grants) when modal opens
	$: if (show && folder?.id) {
		loadAccessGrants();
	}

	const loadAccessGrants = async () => {
		loading = true;
		try {
			const freshFolder = await loadFolderDetails(getAccessToken(), folder.id, true);
			if (freshFolder) {
				accessGrants = freshFolder.access_grants ?? [];
				shareMode = freshFolder.data?.share_mode ?? null;
			}
		} catch (e) {
			toast.error(`${e}`);
			accessGrants = folder?.access_grants ?? [];
			shareMode = folder?.data?.share_mode ?? null;
		} finally {
			loading = false;
		}
	};

	const handleAccessChange = async () => {
		if (!folder || loading) return;
		loading = true;
		try {
			const res = await updateFolderAccessById(
				getAccessToken(),
				folder.id,
				accessGrants,
				shareMode
			);
			if (res) {
				updateFolderDetails(folder.id, res);
				markFolderChatsDirty(folder.id);
				await loadFolderDetails(getAccessToken(), folder.id, true);
				accessGrants = res.access_grants ?? accessGrants;
				toast.success($i18n.t('Saved'));
			}
		} catch (e) {
			toast.error(`${e}`);
			await loadAccessGrants();
		} finally {
			loading = false;
		}
	};
</script>

<Modal ariaLabel={`${$i18n.t('Access')}: ${folder?.name ?? ''}`} size="sm" bind:show>
	<div>
		<div class=" flex justify-between dark:text-base-100 px-5 pt-3 pb-1">
			<div class=" text-sm self-center">
				{$i18n.t('Access')}: {folder?.name ?? ''}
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

		<div class="w-full px-5 pb-4 dark:text-base-0" inert={loading} aria-busy={loading}>
			<AccessControl
				bind:accessGrants
				labels={{
					private: $i18n.t('Restricted'),
					empty: folder?.parent_id ? $i18n.t('No direct access grants.') : undefined
				}}
				onChange={handleAccessChange}
				accessRoles={['read', 'write']}
				defaultPermission="write"
				share={$user?.role === 'admin' || $user?.permissions?.sharing?.folders}
				sharePublic={false}
				shareUsers={$user?.role === 'admin' || $user?.permissions?.access_grants?.allow_users}
				allowGroups={$user?.role === 'admin' ||
					($user?.permissions?.access_grants?.allow_groups ?? true)}
			>
				{#if folder?.parent_id}
					<p class="text-xs text-base-500 dark:text-base-400">
						{$i18n.t('Access granted to parent folders also applies here.')}
					</p>
				{/if}
				<label class="flex w-full items-center justify-between mt-3 mb-1 text-xs">
					<span>{$i18n.t('Sharing mode')}</span>
					<select
						class="bg-transparent text-xs outline-none pe-5"
						bind:value={shareMode}
						disabled={loading}
						on:change={handleAccessChange}
					>
						<option value={null}>{$i18n.t('Clone only')}</option>
						<option value="continue">{$i18n.t('Allow replies')}</option>
					</select>
				</label>
			</AccessControl>
			{#if withoutMachine}
				<p class="mt-2 text-xs text-base-500 dark:text-base-400">
					{$i18n.t(
						"Some people you've shared with can't use {{MACHINE}}. They'll see this folder's chats, not its files.",
						{ MACHINE: machineName }
					)}
				</p>
			{/if}
		</div>
	</div>
</Modal>
