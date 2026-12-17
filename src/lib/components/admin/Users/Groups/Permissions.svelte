<script lang="ts">
	import { getContext, onMount } from 'svelte';
	const i18n = getContext('i18n');

	import Switch from '$lib/components/common/Switch.svelte';
	import AdminSettingRow from '$lib/components/admin/Settings/AdminSettingRow.svelte';
	import AdminSettingSection from '$lib/components/admin/Settings/AdminSettingSection.svelte';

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

<div>
	<!-- {$i18n.t('Default Model')}
	{$i18n.t('Model Filtering')}
	{$i18n.t('Model Permissions')}
	{$i18n.t('No model IDs')} -->

	<AdminSettingSection title={$i18n.t('Workspace Permissions')} first>
		<AdminSettingRow
			label={$i18n.t('Models Access')}
			description={$i18n.t('Allow users to create and edit models in the workspace.')}
			let:labelId
		>
			<Switch bind:state={permissions.workspace.models} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.workspace?.models && !permissions.workspace.models}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.workspace.models}
			<AdminSettingRow
				label={$i18n.t('Import Models')}
				description={$i18n.t('Allow users to import models from a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.models_import} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			<AdminSettingRow
				label={$i18n.t('Export Models')}
				description={$i18n.t('Allow users to export models to a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.models_export} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			<AdminSettingRow
				label={$i18n.t('Hidden Models')}
				description={$i18n.t('Allow selecting hidden models as base models.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.models_hidden} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Knowledge Access')}
			description={$i18n.t('Allow users to create and edit knowledge bases in the workspace.')}
			let:labelId
		>
			<Switch bind:state={permissions.workspace.knowledge} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.workspace?.knowledge && !permissions.workspace.knowledge}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Prompts Access')}
			description={$i18n.t('Allow users to create and edit prompts in the workspace.')}
			let:labelId
		>
			<Switch bind:state={permissions.workspace.prompts} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.workspace?.prompts && !permissions.workspace.prompts}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.workspace.prompts}
			<AdminSettingRow
				label={$i18n.t('Import Prompts')}
				description={$i18n.t('Allow users to import prompts from a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.prompts_import} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			<AdminSettingRow
				label={$i18n.t('Export Prompts')}
				description={$i18n.t('Allow users to export prompts to a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.prompts_export} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
		{/if}
		{#if $config?.features?.enable_tools}
			<AdminSettingRow
				label={$i18n.t('Tools Access')}
				description={$i18n.t('Allow users to create and edit tools. Tools run code on the server.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.tools} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.workspace?.tools && !permissions.workspace.tools}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			{#if permissions.workspace.tools}
				<AdminSettingRow
					label={$i18n.t('Import Tools')}
					description={$i18n.t('Allow users to import tools from a file.')}
					let:labelId
				>
					<Switch bind:state={permissions.workspace.tools_import} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				<AdminSettingRow
					label={$i18n.t('Export Tools')}
					description={$i18n.t('Allow users to export tools to a file.')}
					let:labelId
				>
					<Switch bind:state={permissions.workspace.tools_export} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Skills Access')}
			description={$i18n.t(
				'Allow users to create and edit skills. Skills can run code on the server.'
			)}
			let:labelId
		>
			<Switch bind:state={permissions.workspace.skills} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.workspace?.skills && !permissions.workspace.skills}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.workspace.skills}
			<AdminSettingRow
				label={$i18n.t('Import Skills')}
				description={$i18n.t('Allow users to import skills from a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.skills_import} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			<AdminSettingRow
				label={$i18n.t('Export Skills')}
				description={$i18n.t('Allow users to export skills to a file.')}
				let:labelId
			>
				<Switch bind:state={permissions.workspace.skills_export} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
		{/if}
	</AdminSettingSection>
	<AdminSettingSection title={$i18n.t('Sharing Permissions')}>
		<AdminSettingRow
			label={$i18n.t('Models Sharing')}
			description={$i18n.t('Allow users to share their models with other users and groups.')}
			let:labelId
		>
			<Switch bind:state={permissions.sharing.models} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.sharing?.models && !permissions.sharing.models}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.sharing.models}
			<AdminSettingRow
				label={$i18n.t('Models Public Sharing')}
				description={$i18n.t('Allow users to make their models visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_models} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_models && !permissions.sharing.public_models}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Knowledge Sharing')}
			description={$i18n.t('Allow users to share their knowledge with other users and groups.')}
			let:labelId
		>
			<Switch bind:state={permissions.sharing.knowledge} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.sharing?.knowledge && !permissions.sharing.knowledge}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.sharing.knowledge}
			<AdminSettingRow
				label={$i18n.t('Knowledge Public Sharing')}
				description={$i18n.t('Allow users to make their knowledge visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_knowledge} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_knowledge && !permissions.sharing.public_knowledge}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Prompts Sharing')}
			description={$i18n.t('Allow users to share their prompts with other users and groups.')}
			let:labelId
		>
			<Switch bind:state={permissions.sharing.prompts} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.sharing?.prompts && !permissions.sharing.prompts}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.sharing.prompts}
			<AdminSettingRow
				label={$i18n.t('Prompts Public Sharing')}
				description={$i18n.t('Allow users to make their prompts visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_prompts} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_prompts && !permissions.sharing.public_prompts}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Tools Sharing')}
			description={$i18n.t('Allow users to share their tools with other users and groups.')}
			let:labelId
		>
			<Switch bind:state={permissions.sharing.tools} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.sharing?.tools && !permissions.sharing.tools}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.sharing.tools}
			<AdminSettingRow
				label={$i18n.t('Tools Public Sharing')}
				description={$i18n.t('Allow users to make their tools visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_tools} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_tools && !permissions.sharing.public_tools}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Skills Sharing')}
			description={$i18n.t('Allow users to share their skills with other users and groups.')}
			let:labelId
		>
			<Switch bind:state={permissions.sharing.skills} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.sharing?.skills && !permissions.sharing.skills}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.sharing.skills}
			<AdminSettingRow
				label={$i18n.t('Skills Public Sharing')}
				description={$i18n.t('Allow users to make their skills visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_skills} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_skills && !permissions.sharing.public_skills}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_notes}
			<AdminSettingRow
				label={$i18n.t('Notes Sharing')}
				description={$i18n.t('Allow users to share their notes with other users and groups.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.notes} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.notes && !permissions.sharing.notes}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			{#if permissions.sharing.notes}
				<AdminSettingRow
					label={$i18n.t('Notes Public Sharing')}
					description={$i18n.t('Allow users to make their notes visible to all users.')}
					let:labelId
				>
					<Switch bind:state={permissions.sharing.public_notes} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if defaultPermissions?.sharing?.public_notes && !permissions.sharing.public_notes}
					<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</p>
				{/if}
			{/if}
		{/if}
		{#if $config?.features?.enable_canvas}
			<AdminSettingRow
				label={$i18n.t('Canvas Sharing')}
				description={$i18n.t('Allow users to share their canvases with other users and groups.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.canvas} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.canvas && !permissions.sharing.canvas}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			{#if permissions.sharing.canvas}
				<AdminSettingRow
					label={$i18n.t('Canvas Public Sharing')}
					description={$i18n.t('Allow users to make their canvases visible to all users.')}
					let:labelId
				>
					<Switch bind:state={permissions.sharing.public_canvas} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if defaultPermissions?.sharing?.public_canvas && !permissions.sharing.public_canvas}
					<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</p>
				{/if}
			{/if}
		{/if}
		{#if $config?.features?.enable_artifacts}
			<AdminSettingRow
				label={$i18n.t('Artifacts Sharing')}
				description={$i18n.t('Allow users to share their artifacts with other users and groups.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.artifacts} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.artifacts && !permissions.sharing.artifacts}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			{#if permissions.sharing.artifacts}
				<AdminSettingRow
					label={$i18n.t('Artifacts Public Sharing')}
					description={$i18n.t('Allow users to make their artifacts visible to all users.')}
					let:labelId
				>
					<Switch bind:state={permissions.sharing.public_artifacts} ariaLabelledbyId={labelId} />
				</AdminSettingRow>
				{#if defaultPermissions?.sharing?.public_artifacts && !permissions.sharing.public_artifacts}
					<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
						{$i18n.t('This is a default user permission and will remain enabled.')}
					</p>
				{/if}
			{/if}
		{/if}
		{#if $config?.features?.enable_folders}
			<AdminSettingRow
				label={$i18n.t('Folders Sharing')}
				description={$i18n.t('Allow users to share their folders with other users and groups.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.folders} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.folders && !permissions.sharing.folders}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_automations}
			<AdminSettingRow
				label={$i18n.t('Automations Sharing')}
				description={$i18n.t('Allow users to share their automations with other users and groups.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.automations} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.automations && !permissions.sharing.automations}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if permissions.chat.share}
			<AdminSettingRow
				label={$i18n.t('Chats Public Sharing')}
				description={$i18n.t('Allow users to share chats with all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_chats} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_chats && !permissions.sharing.public_chats}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			<AdminSettingRow
				label={$i18n.t('Chats Open Sharing')}
				description={$i18n.t('Allow users to share chats with anyone who has the link.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.open_chats} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.open_chats && !permissions.sharing.open_chats}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_calendar && permissions.features.calendar}
			<AdminSettingRow
				label={$i18n.t('Calendars Public Sharing')}
				description={$i18n.t('Allow users to make their calendars visible to all users.')}
				let:labelId
			>
				<Switch bind:state={permissions.sharing.public_calendars} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.sharing?.public_calendars && !permissions.sharing.public_calendars}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
	</AdminSettingSection>
	<AdminSettingSection title={$i18n.t('Access Grants')}>
		<AdminSettingRow
			label={$i18n.t('Allow Sharing With Users')}
			description={$i18n.t('Allow users to pick individual users when sharing.')}
			let:labelId
		>
			<Switch bind:state={permissions.access_grants.allow_users} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.access_grants?.allow_users && !permissions.access_grants.allow_users}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Sharing With Groups')}
			description={$i18n.t('Allow users to pick groups when sharing.')}
			let:labelId
		>
			<Switch bind:state={permissions.access_grants.allow_groups} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.access_grants?.allow_groups && !permissions.access_grants.allow_groups}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if $config?.features?.enable_teams}
			<AdminSettingRow
				label={$i18n.t('Allow Sharing With Teams')}
				description={$i18n.t('Allow users to pick teams when sharing.')}
				let:labelId
			>
				<Switch bind:state={permissions.access_grants.allow_teams} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.access_grants?.allow_teams && !permissions.access_grants.allow_teams}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
	</AdminSettingSection>
	<AdminSettingSection title={$i18n.t('Chat Permissions')}>
		<AdminSettingRow
			label={$i18n.t('Allow File Upload')}
			description={$i18n.t('Allow users to attach files to chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.file_upload} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.file_upload && !permissions.chat.file_upload}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Web Upload')}
			description={$i18n.t('Allow users to attach web pages to chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.web_upload} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.web_upload && !permissions.chat.web_upload}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Controls')}
			description={$i18n.t('Allow users to open the chat controls panel.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.controls} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.controls && !permissions.chat.controls}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.chat.controls}
			<AdminSettingRow
				label={$i18n.t('Allow Chat Valves')}
				description={$i18n.t('Allow users to change tool and function valves in chat controls.')}
				let:labelId
			>
				<Switch bind:state={permissions.chat.valves} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.chat?.valves && !permissions.chat.valves}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			<AdminSettingRow
				label={$i18n.t('Allow Chat System Prompt')}
				description={$i18n.t('Allow users to set a system prompt in chat controls.')}
				let:labelId
			>
				<Switch bind:state={permissions.chat.system_prompt} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.chat?.system_prompt && !permissions.chat.system_prompt}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
			<AdminSettingRow
				label={$i18n.t('Allow Chat Params')}
				description={$i18n.t(
					'Allow users to change model parameters, such as temperature, in chat controls.'
				)}
				let:labelId
			>
				<Switch bind:state={permissions.chat.params} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.chat?.params && !permissions.chat.params}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Edit')}
			description={$i18n.t('Allow users to edit messages.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.edit} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.edit && !permissions.chat.edit}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Delete')}
			description={$i18n.t('Allow users to delete chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.delete} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.delete && !permissions.chat.delete}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Delete Messages')}
			description={$i18n.t('Allow users to delete single messages in a chat.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.delete_message} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.delete_message && !permissions.chat.delete_message}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Continue Response')}
			description={$i18n.t('Allow users to ask the model to continue a response.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.continue_response} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.continue_response && !permissions.chat.continue_response}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Regenerate Response')}
			description={$i18n.t('Allow users to regenerate a response.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.regenerate_response} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.regenerate_response && !permissions.chat.regenerate_response}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if $config?.features?.enable_message_rating}
			<AdminSettingRow
				label={$i18n.t('Allow Rate Response')}
				description={$i18n.t('Allow users to rate responses.')}
				let:labelId
			>
				<Switch bind:state={permissions.chat.rate_response} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.chat?.rate_response && !permissions.chat.rate_response}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Share')}
			description={$i18n.t('Allow users to share chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.share} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.share && !permissions.chat.share}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Export')}
			description={$i18n.t('Allow users to export chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.export} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.export && !permissions.chat.export}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Chat Import')}
			description={$i18n.t('Allow users to import chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat['import']} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.import && !permissions.chat['import']}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Speech to Text')}
			description={$i18n.t('Allow users to dictate messages with their microphone.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.stt} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.stt && !permissions.chat.stt}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Text to Speech')}
			description={$i18n.t('Allow users to have responses read aloud.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.tts} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.tts && !permissions.chat.tts}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Call')}
			description={$i18n.t('Allow users to start voice calls with models.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.call} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.call && !permissions.chat.call}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Multiple Models in Chat')}
			description={$i18n.t('Allow users to chat with more than one model at once.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.multiple_models} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.multiple_models && !permissions.chat.multiple_models}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Temporary Chat')}
			description={$i18n.t('Allow users to start chats that are not saved.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.temporary} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.temporary && !permissions.chat.temporary}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
		{#if permissions.chat.temporary || defaultPermissions?.chat?.temporary}
			<AdminSettingRow
				label={$i18n.t('Enforce Temporary Chat')}
				description={$i18n.t('Make every chat temporary, so no chats are saved.')}
				let:labelId
			>
				<Switch bind:state={permissions.chat.temporary_enforced} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.chat?.temporary_enforced && !permissions.chat.temporary_enforced}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		<AdminSettingRow
			label={$i18n.t('Allow Side Chat')}
			description={$i18n.t('Allow users to open side chats.')}
			let:labelId
		>
			<Switch bind:state={permissions.chat.side_chat} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.chat?.side_chat && !permissions.chat.side_chat}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
	</AdminSettingSection>
	<AdminSettingSection title={$i18n.t('Features Permissions')}>
		{#if $config?.features?.enable_api_keys}
			<AdminSettingRow
				label={$i18n.t('API Keys')}
				description={$i18n.t('Allow users to create API keys.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.api_keys} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.api_keys && !permissions.features.api_keys}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_notes}
			<AdminSettingRow
				label={$i18n.t('Notes')}
				description={$i18n.t('Allow users to write notes.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.notes} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.notes && !permissions.features.notes}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_canvas}
			<AdminSettingRow
				label={$i18n.t('Canvas')}
				description={$i18n.t('Allow users to use Canvas.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.canvas} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.canvas && !permissions.features.canvas}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_artifacts}
			<AdminSettingRow
				label={$i18n.t('Artifacts')}
				description={$i18n.t('Allow users to use artifacts.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.artifacts} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.artifacts && !permissions.features.artifacts}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_channels}
			<AdminSettingRow
				label={$i18n.t('Channels')}
				description={$i18n.t('Allow users to use channels.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.channels} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.channels && !permissions.features.channels}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_teams}
			<AdminSettingRow
				label={$i18n.t('Create Teams')}
				description={$i18n.t('Allow users to create teams.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.teams} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.teams && !permissions.features.teams}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_channels && $config?.features?.enable_encrypted_channels}
			<AdminSettingRow
				label={$i18n.t('Encrypted Channels')}
				description={$i18n.t('Allow users to create encrypted channels.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.encrypted_channels} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.encrypted_channels && !permissions.features.encrypted_channels}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_folders}
			<AdminSettingRow
				label={$i18n.t('Folders')}
				description={$i18n.t('Allow users to organize chats in folders.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.folders} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.folders && !permissions.features.folders}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_web_search}
			<AdminSettingRow
				label={$i18n.t('Web Search')}
				description={$i18n.t('Allow users to search the web from chats.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.web_search} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.web_search && !permissions.features.web_search}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_image_generation}
			<AdminSettingRow
				label={$i18n.t('Image Generation')}
				description={$i18n.t('Allow users to generate images.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.image_generation} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.image_generation && !permissions.features.image_generation}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_video_generation}
			<AdminSettingRow
				label={$i18n.t('Video Generation')}
				description={$i18n.t('Allow users to generate videos.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.video_generation} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.video_generation && !permissions.features.video_generation}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_code_interpreter}
			<AdminSettingRow
				label={$i18n.t('Code Interpreter')}
				description={$i18n.t('Allow users to let models run code in chats.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.code_interpreter} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.code_interpreter && !permissions.features.code_interpreter}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_memories}
			<AdminSettingRow
				label={$i18n.t('Memories')}
				description={$i18n.t('Allow users to save memories that models can recall.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.memories} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.memories && !permissions.features.memories}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_subagents}
			<AdminSettingRow
				label={$i18n.t('Subagents')}
				description={$i18n.t('Allow users to have models hand work to subagents.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.subagents} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.subagents && !permissions.features.subagents}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_automations}
			<AdminSettingRow
				label={$i18n.t('Automations')}
				description={$i18n.t('Allow users to create automations that run prompts on a schedule.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.automations} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.automations && !permissions.features.automations}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_calendar}
			<AdminSettingRow
				label={$i18n.t('Calendar')}
				description={$i18n.t('Allow users to use the calendar.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.calendar} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.calendar && !permissions.features.calendar}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.enable_user_webhooks}
			<AdminSettingRow
				label={$i18n.t('User Webhooks')}
				description={$i18n.t('Allow users to get notifications through their own webhooks.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.webhooks} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.webhooks && !permissions.features.webhooks}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
		{#if $config?.features?.tether}
			<AdminSettingRow
				label={$i18n.t('Tether')}
				description={$i18n.t('Allow users to connect their computers with the Tether desktop app.')}
				let:labelId
			>
				<Switch bind:state={permissions.features.tether} ariaLabelledbyId={labelId} />
			</AdminSettingRow>
			{#if defaultPermissions?.features?.tether && !permissions.features.tether}
				<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
					{$i18n.t('This is a default user permission and will remain enabled.')}
				</p>
			{/if}
		{/if}
	</AdminSettingSection>
	<AdminSettingSection title={$i18n.t('Settings Permissions')}>
		<AdminSettingRow
			label={$i18n.t('Interface Settings Access')}
			description={$i18n.t('Allow users to change their interface settings.')}
			let:labelId
		>
			<Switch bind:state={permissions.settings.interface} ariaLabelledbyId={labelId} />
		</AdminSettingRow>
		{#if defaultPermissions?.settings?.interface && !permissions.settings.interface}
			<p class="-mt-0.5 text-[0.6875rem] text-base-500 dark:text-base-400">
				{$i18n.t('This is a default user permission and will remain enabled.')}
			</p>
		{/if}
	</AdminSettingSection>
</div>
