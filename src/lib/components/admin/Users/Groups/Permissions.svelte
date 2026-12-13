<script lang="ts">
	import { getContext, onMount } from 'svelte';
	const i18n = getContext('i18n');

	import Switch from '$lib/components/common/Switch.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';

	import { DEFAULT_PERMISSIONS } from '$lib/constants/permissions';
	import { config } from '$lib/stores';

	export let permissions: Record<string, any> = {};
	export let defaultPermissions: Record<string, any> = {};

	// Reactive statement to ensure all fields are present in `permissions`
	$: {
		permissions = fillMissingProperties(permissions, DEFAULT_PERMISSIONS);
	}

	function fillMissingProperties(obj: any, defaults: any) {
		return {
			...defaults,
			...obj,
			workspace: { ...defaults.workspace, ...obj.workspace },
			sharing: { ...defaults.sharing, ...obj.sharing },
			access_grants: { ...defaults.access_grants, ...obj.access_grants },
			chat: { ...defaults.chat, ...obj.chat },
			features: { ...defaults.features, ...obj.features },
			settings: { ...defaults.settings, ...obj.settings }
		};
	}

	onMount(() => {
		permissions = fillMissingProperties(permissions, DEFAULT_PERMISSIONS);
	});
</script>

<div class="flex flex-col gap-8">
	<!-- {$i18n.t('Default Model')}
	{$i18n.t('Model Filtering')}
	{$i18n.t('Model Permissions')}
	{$i18n.t('No model IDs')} -->

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Workspace Permissions')}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Models Access')}
				</div>
				<Switch bind:state={permissions.workspace.models} ariaLabel={$i18n.t('Models Access')} />
			</div>

			{#if permissions.workspace.models}
				<div class="ms-2 flex flex-col gap-2 py-1">
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Import Models')}
						</div>
						<Switch
							bind:state={permissions.workspace.models_import}
							ariaLabel={$i18n.t('Import Models')}
						/>
					</div>
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Export Models')}
						</div>
						<Switch
							bind:state={permissions.workspace.models_export}
							ariaLabel={$i18n.t('Export Models')}
						/>
					</div>
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<Tooltip content={$i18n.t('Allow selecting hidden models as base models.')}>
							<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
								{$i18n.t('Hidden Models')}
							</div>
						</Tooltip>
						<Switch
							bind:state={permissions.workspace.models_hidden}
							ariaLabel={$i18n.t('Hidden Models')}
						/>
					</div>
				</div>
			{:else if defaultPermissions?.workspace?.models}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Knowledge Access')}
				</div>
				<Switch
					bind:state={permissions.workspace.knowledge}
					ariaLabel={$i18n.t('Knowledge Access')}
				/>
			</div>
			{#if defaultPermissions?.workspace?.knowledge && !permissions.workspace.knowledge}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Prompts Access')}
				</div>
				<Switch bind:state={permissions.workspace.prompts} ariaLabel={$i18n.t('Prompts Access')} />
			</div>

			{#if permissions.workspace.prompts}
				<div class="ms-2 flex flex-col gap-2 py-1">
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Import Prompts')}
						</div>
						<Switch
							bind:state={permissions.workspace.prompts_import}
							ariaLabel={$i18n.t('Import Prompts')}
						/>
					</div>
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Export Prompts')}
						</div>
						<Switch
							bind:state={permissions.workspace.prompts_export}
							ariaLabel={$i18n.t('Export Prompts')}
						/>
					</div>
				</div>
			{:else if defaultPermissions?.workspace?.prompts}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if $config?.features?.enable_tools}
			<div class="flex flex-col w-full">
				<Tooltip
					className="my-1 flex min-h-7 w-full items-center justify-between gap-2.5"
					content={$i18n.t(
						'Warning: Enabling this will allow users to upload arbitrary code on the server.'
					)}
					placement="top-start"
				>
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Tools Access')}
					</div>
					<Switch bind:state={permissions.workspace.tools} ariaLabel={$i18n.t('Tools Access')} />
				</Tooltip>

				{#if permissions.workspace.tools}
					<div class="ms-2 flex flex-col gap-2 py-1">
						<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
							<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
								{$i18n.t('Import Tools')}
							</div>
							<Switch
								bind:state={permissions.workspace.tools_import}
								ariaLabel={$i18n.t('Import Tools')}
							/>
						</div>
						<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
							<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
								{$i18n.t('Export Tools')}
							</div>
							<Switch
								bind:state={permissions.workspace.tools_export}
								ariaLabel={$i18n.t('Export Tools')}
							/>
						</div>
					</div>
				{:else if defaultPermissions?.workspace?.tools}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<Tooltip
				className="my-1 flex min-h-7 w-full items-center justify-between gap-2.5"
				content={$i18n.t(
					'Warning: Enabling this will allow users to upload arbitrary code on the server.'
				)}
				placement="top-start"
			>
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Skills Access')}
				</div>
				<Switch bind:state={permissions.workspace.skills} ariaLabel={$i18n.t('Skills Access')} />
			</Tooltip>

			{#if permissions.workspace.skills}
				<div class="ms-2 flex flex-col gap-2 py-1">
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Import Skills')}
						</div>
						<Switch
							bind:state={permissions.workspace.skills_import}
							ariaLabel={$i18n.t('Import Skills')}
						/>
					</div>
					<div class="flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Export Skills')}
						</div>
						<Switch
							bind:state={permissions.workspace.skills_export}
							ariaLabel={$i18n.t('Export Skills')}
						/>
					</div>
				</div>
			{:else if defaultPermissions?.workspace?.skills}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>
	</div>

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Sharing Permissions')}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Models Sharing')}
				</div>
				<Switch bind:state={permissions.sharing.models} ariaLabel={$i18n.t('Models Sharing')} />
			</div>
			{#if defaultPermissions?.sharing?.models && !permissions.sharing.models}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.sharing.models}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Models Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_models}
						ariaLabel={$i18n.t('Models Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_models && !permissions.sharing.public_models}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Knowledge Sharing')}
				</div>
				<Switch
					bind:state={permissions.sharing.knowledge}
					ariaLabel={$i18n.t('Knowledge Sharing')}
				/>
			</div>
			{#if defaultPermissions?.sharing?.knowledge && !permissions.sharing.knowledge}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.sharing.knowledge}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Knowledge Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_knowledge}
						ariaLabel={$i18n.t('Knowledge Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_knowledge && !permissions.sharing.public_knowledge}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Prompts Sharing')}
				</div>
				<Switch bind:state={permissions.sharing.prompts} ariaLabel={$i18n.t('Prompts Sharing')} />
			</div>
			{#if defaultPermissions?.sharing?.prompts && !permissions.sharing.prompts}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.sharing.prompts}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Prompts Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_prompts}
						ariaLabel={$i18n.t('Prompts Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_prompts && !permissions.sharing.public_prompts}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Tools Sharing')}
				</div>
				<Switch bind:state={permissions.sharing.tools} ariaLabel={$i18n.t('Tools Sharing')} />
			</div>
			{#if defaultPermissions?.sharing?.tools && !permissions.sharing.tools}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.sharing.tools}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Tools Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_tools}
						ariaLabel={$i18n.t('Tools Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_tools && !permissions.sharing.public_tools}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Skills Sharing')}
				</div>
				<Switch bind:state={permissions.sharing.skills} ariaLabel={$i18n.t('Skills Sharing')} />
			</div>
			{#if defaultPermissions?.sharing?.skills && !permissions.sharing.skills}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.sharing.skills}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Skills Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_skills}
						ariaLabel={$i18n.t('Skills Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_skills && !permissions.sharing.public_skills}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_notes}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Notes Sharing')}
					</div>
					<Switch bind:state={permissions.sharing.notes} ariaLabel={$i18n.t('Notes Sharing')} />
				</div>
				{#if defaultPermissions?.sharing?.notes && !permissions.sharing.notes}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>

			{#if permissions.sharing.notes}
				<div class="flex flex-col w-full">
					<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
						<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
							{$i18n.t('Notes Public Sharing')}
						</div>
						<Switch
							bind:state={permissions.sharing.public_notes}
							ariaLabel={$i18n.t('Notes Public Sharing')}
						/>
					</div>
					{#if defaultPermissions?.sharing?.public_notes && !permissions.sharing.public_notes}
						<div>
							<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
								{$i18n.t('This is a default user permission and will remain enabled.')}
							</div>
						</div>
					{/if}
				</div>
			{/if}
		{/if}

		{#if $config?.features?.enable_folders}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Folders Sharing')}
					</div>
					<Switch bind:state={permissions.sharing.folders} ariaLabel={$i18n.t('Folders Sharing')} />
				</div>
				{#if defaultPermissions?.sharing?.folders && !permissions.sharing.folders}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_automations}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Automations Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.automations}
						ariaLabel={$i18n.t('Automations Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.automations && !permissions.sharing.automations}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if permissions.chat.share}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Chats Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_chats}
						ariaLabel={$i18n.t('Chats Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_chats && !permissions.sharing.public_chats}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>

			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Chats Open Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.open_chats}
						ariaLabel={$i18n.t('Chats Open Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.open_chats && !permissions.sharing.open_chats}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_calendar && permissions.features.calendar}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Calendars Public Sharing')}
					</div>
					<Switch
						bind:state={permissions.sharing.public_calendars}
						ariaLabel={$i18n.t('Calendars Public Sharing')}
					/>
				</div>
				{#if defaultPermissions?.sharing?.public_calendars && !permissions.sharing.public_calendars}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}
	</div>

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Access Grants')}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Sharing With Users')}
				</div>
				<Switch
					bind:state={permissions.access_grants.allow_users}
					ariaLabel={$i18n.t('Allow Sharing With Users')}
				/>
			</div>
			{#if defaultPermissions?.access_grants?.allow_users && !permissions.access_grants.allow_users}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Sharing With Groups')}
				</div>
				<Switch
					bind:state={permissions.access_grants.allow_groups}
					ariaLabel={$i18n.t('Allow Sharing With Groups')}
				/>
			</div>
			{#if defaultPermissions?.access_grants?.allow_groups && !permissions.access_grants.allow_groups}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if $config?.features?.enable_teams}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Allow Sharing With Teams')}
					</div>
					<Switch
						bind:state={permissions.access_grants.allow_teams}
						ariaLabel={$i18n.t('Allow Sharing With Teams')}
					/>
				</div>
				{#if defaultPermissions?.access_grants?.allow_teams && !permissions.access_grants.allow_teams}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}
	</div>

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Chat Permissions')}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow File Upload')}
				</div>
				<Switch
					bind:state={permissions.chat.file_upload}
					ariaLabel={$i18n.t('Allow File Upload')}
				/>
			</div>
			{#if defaultPermissions?.chat?.file_upload && !permissions.chat.file_upload}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Web Upload')}
				</div>
				<Switch bind:state={permissions.chat.web_upload} ariaLabel={$i18n.t('Allow Web Upload')} />
			</div>
			{#if defaultPermissions?.chat?.web_upload && !permissions.chat.web_upload}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Controls')}
				</div>
				<Switch bind:state={permissions.chat.controls} ariaLabel={$i18n.t('Allow Chat Controls')} />
			</div>
			{#if defaultPermissions?.chat?.controls && !permissions.chat.controls}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.chat.controls}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Allow Chat Valves')}
					</div>
					<Switch bind:state={permissions.chat.valves} ariaLabel={$i18n.t('Allow Chat Valves')} />
				</div>
				{#if defaultPermissions?.chat?.valves && !permissions.chat.valves}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>

			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Allow Chat System Prompt')}
					</div>
					<Switch
						bind:state={permissions.chat.system_prompt}
						ariaLabel={$i18n.t('Allow Chat System Prompt')}
					/>
				</div>
				{#if defaultPermissions?.chat?.system_prompt && !permissions.chat.system_prompt}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>

			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Allow Chat Params')}
					</div>
					<Switch bind:state={permissions.chat.params} ariaLabel={$i18n.t('Allow Chat Params')} />
				</div>
				{#if defaultPermissions?.chat?.params && !permissions.chat.params}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Edit')}
				</div>
				<Switch bind:state={permissions.chat.edit} ariaLabel={$i18n.t('Allow Chat Edit')} />
			</div>
			{#if defaultPermissions?.chat?.edit && !permissions.chat.edit}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Delete')}
				</div>
				<Switch bind:state={permissions.chat.delete} ariaLabel={$i18n.t('Allow Chat Delete')} />
			</div>
			{#if defaultPermissions?.chat?.delete && !permissions.chat.delete}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Delete Messages')}
				</div>
				<Switch
					bind:state={permissions.chat.delete_message}
					ariaLabel={$i18n.t('Allow Delete Messages')}
				/>
			</div>
			{#if defaultPermissions?.chat?.delete_message && !permissions.chat.delete_message}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Continue Response')}
				</div>
				<Switch
					bind:state={permissions.chat.continue_response}
					ariaLabel={$i18n.t('Allow Continue Response')}
				/>
			</div>
			{#if defaultPermissions?.chat?.continue_response && !permissions.chat.continue_response}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Regenerate Response')}
				</div>
				<Switch
					bind:state={permissions.chat.regenerate_response}
					ariaLabel={$i18n.t('Allow Regenerate Response')}
				/>
			</div>
			{#if defaultPermissions?.chat?.regenerate_response && !permissions.chat.regenerate_response}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if $config?.features?.enable_message_rating}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Allow Rate Response')}
					</div>
					<Switch
						bind:state={permissions.chat.rate_response}
						ariaLabel={$i18n.t('Allow Rate Response')}
					/>
				</div>
				{#if defaultPermissions?.chat?.rate_response && !permissions.chat.rate_response}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Share')}
				</div>
				<Switch bind:state={permissions.chat.share} ariaLabel={$i18n.t('Allow Chat Share')} />
			</div>
			{#if defaultPermissions?.chat?.share && !permissions.chat.share}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Export')}
				</div>
				<Switch bind:state={permissions.chat.export} ariaLabel={$i18n.t('Allow Chat Export')} />
			</div>
			{#if defaultPermissions?.chat?.export && !permissions.chat.export}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Chat Import')}
				</div>
				<Switch bind:state={permissions.chat['import']} ariaLabel={$i18n.t('Allow Chat Import')} />
			</div>
			{#if defaultPermissions?.chat?.import && !permissions.chat['import']}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Speech to Text')}
				</div>
				<Switch bind:state={permissions.chat.stt} ariaLabel={$i18n.t('Allow Speech to Text')} />
			</div>
			{#if defaultPermissions?.chat?.stt && !permissions.chat.stt}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Text to Speech')}
				</div>
				<Switch bind:state={permissions.chat.tts} ariaLabel={$i18n.t('Allow Text to Speech')} />
			</div>
			{#if defaultPermissions?.chat?.tts && !permissions.chat.tts}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Call')}
				</div>
				<Switch bind:state={permissions.chat.call} ariaLabel={$i18n.t('Allow Call')} />
			</div>
			{#if defaultPermissions?.chat?.call && !permissions.chat.call}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Multiple Models in Chat')}
				</div>
				<Switch
					bind:state={permissions.chat.multiple_models}
					ariaLabel={$i18n.t('Allow Multiple Models in Chat')}
				/>
			</div>
			{#if defaultPermissions?.chat?.multiple_models && !permissions.chat.multiple_models}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Temporary Chat')}
				</div>
				<Switch
					bind:state={permissions.chat.temporary}
					ariaLabel={$i18n.t('Allow Temporary Chat')}
				/>
			</div>
			{#if defaultPermissions?.chat?.temporary && !permissions.chat.temporary}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>

		{#if permissions.chat.temporary || defaultPermissions?.chat?.temporary}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Enforce Temporary Chat')}
					</div>
					<Switch
						bind:state={permissions.chat.temporary_enforced}
						ariaLabel={$i18n.t('Enforce Temporary Chat')}
					/>
				</div>
				{#if defaultPermissions?.chat?.temporary_enforced && !permissions.chat.temporary_enforced}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Allow Side Chat')}
				</div>
				<Switch bind:state={permissions.chat.side_chat} ariaLabel={$i18n.t('Allow Side Chat')} />
			</div>
			{#if defaultPermissions?.chat?.side_chat && !permissions.chat.side_chat}
				<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</div>
			{/if}
		</div>
	</div>

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Features Permissions')}
		</div>

		{#if $config?.features?.enable_api_keys}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('API Keys')}
					</div>
					<Switch bind:state={permissions.features.api_keys} ariaLabel={$i18n.t('API Keys')} />
				</div>
				{#if defaultPermissions?.features?.api_keys && !permissions.features.api_keys}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_notes}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Notes')}
					</div>
					<Switch bind:state={permissions.features.notes} ariaLabel={$i18n.t('Notes')} />
				</div>
				{#if defaultPermissions?.features?.notes && !permissions.features.notes}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_channels}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Channels')}
					</div>
					<Switch bind:state={permissions.features.channels} ariaLabel={$i18n.t('Channels')} />
				</div>
				{#if defaultPermissions?.features?.channels && !permissions.features.channels}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_teams}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Create Teams')}
					</div>
					<Switch bind:state={permissions.features.teams} ariaLabel={$i18n.t('Create Teams')} />
				</div>
				{#if defaultPermissions?.features?.teams && !permissions.features.teams}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_channels && $config?.features?.enable_encrypted_channels}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Encrypted Channels')}
					</div>
					<Switch
						bind:state={permissions.features.encrypted_channels}
						ariaLabel={$i18n.t('Encrypted Channels')}
					/>
				</div>
				{#if defaultPermissions?.features?.encrypted_channels && !permissions.features.encrypted_channels}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_folders}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Folders')}
					</div>
					<Switch bind:state={permissions.features.folders} ariaLabel={$i18n.t('Folders')} />
				</div>
				{#if defaultPermissions?.features?.folders && !permissions.features.folders}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_web_search}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Web Search')}
					</div>
					<Switch bind:state={permissions.features.web_search} ariaLabel={$i18n.t('Web Search')} />
				</div>
				{#if defaultPermissions?.features?.web_search && !permissions.features.web_search}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_image_generation}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Image Generation')}
					</div>
					<Switch
						bind:state={permissions.features.image_generation}
						ariaLabel={$i18n.t('Image Generation')}
					/>
				</div>
				{#if defaultPermissions?.features?.image_generation && !permissions.features.image_generation}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_video_generation}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Video Generation')}
					</div>
					<Switch
						bind:state={permissions.features.video_generation}
						ariaLabel={$i18n.t('Video Generation')}
					/>
				</div>
				{#if defaultPermissions?.features?.video_generation && !permissions.features.video_generation}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_code_interpreter}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Code Interpreter')}
					</div>
					<Switch
						bind:state={permissions.features.code_interpreter}
						ariaLabel={$i18n.t('Code Interpreter')}
					/>
				</div>
				{#if defaultPermissions?.features?.code_interpreter && !permissions.features.code_interpreter}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_memories}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Memories')}
					</div>
					<Switch bind:state={permissions.features.memories} ariaLabel={$i18n.t('Memories')} />
				</div>
				{#if defaultPermissions?.features?.memories && !permissions.features.memories}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_subagents}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Sub-agents')}
					</div>
					<Switch bind:state={permissions.features.subagents} ariaLabel={$i18n.t('Sub-agents')} />
				</div>
				{#if defaultPermissions?.features?.subagents && !permissions.features.subagents}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_automations}
			<div class="flex flex-col w-full">
				<Tooltip
					className="my-1 flex min-h-7 w-full items-center justify-between gap-2.5"
					content={$i18n.t(
						'Warning: Enabling this will allow users to run scheduled prompts automatically.'
					)}
					placement="top-start"
				>
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Automations')}
					</div>
					<Switch
						bind:state={permissions.features.automations}
						ariaLabel={$i18n.t('Automations')}
					/>
				</Tooltip>
				{#if defaultPermissions?.features?.automations && !permissions.features.automations}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_calendar}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Calendar')}
					</div>
					<Switch bind:state={permissions.features.calendar} ariaLabel={$i18n.t('Calendar')} />
				</div>
				{#if defaultPermissions?.features?.calendar && !permissions.features.calendar}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.enable_user_webhooks}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('User Webhooks')}
					</div>
					<Switch bind:state={permissions.features.webhooks} ariaLabel={$i18n.t('User Webhooks')} />
				</div>
				{#if defaultPermissions?.features?.webhooks && !permissions.features.webhooks}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}

		{#if $config?.features?.tether}
			<div class="flex flex-col w-full">
				<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
					<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
						{$i18n.t('Tether')}
					</div>
					<Switch bind:state={permissions.features.tether} ariaLabel={$i18n.t('Tether')} />
				</div>
				{#if defaultPermissions?.features?.tether && !permissions.features.tether}
					<div>
						<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
							{$i18n.t('This is a default user permission and will remain enabled.')}
						</div>
					</div>
				{/if}
			</div>
		{/if}
	</div>

	<div>
		<div class="mb-3 text-[0.8125rem] font-[450] text-base-900 dark:text-base-100">
			{$i18n.t('Settings Permissions')}
		</div>

		<div class="flex flex-col w-full">
			<div class="my-1 flex min-h-7 w-full items-center justify-between gap-2.5">
				<div class="min-w-0 text-xs text-base-800 dark:text-base-200">
					{$i18n.t('Interface Settings Access')}
				</div>
				<Switch
					bind:state={permissions.settings.interface}
					ariaLabel={$i18n.t('Interface Settings Access')}
				/>
			</div>
			{#if defaultPermissions?.settings?.interface && !permissions.settings.interface}
				<div>
					<div class="pb-1 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</div>
				</div>
			{/if}
		</div>
	</div>
</div>
