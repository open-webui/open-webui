<script lang="ts">
	import { getContext } from 'svelte';
	import type { Writable } from 'svelte/store';
	import type { i18n as i18nType } from 'i18next';
	import { config, visibleControls } from '$lib/stores';
	import ModelSettingToggle from './ModelSettingToggle.svelte';
	import ModelSettingsSection from './ModelSettingsSection.svelte';

	const i18n: Writable<i18nType> = getContext('i18n');

	let toolLabels;
	$: toolLabels = {
		visualizations: {
			label: $i18n.t('settings.admin.models.builtinTools.visualizations.label'),
			description: $i18n.t('settings.admin.models.builtinTools.visualizations.description')
		},
		time: {
			label: $i18n.t('settings.admin.models.builtinTools.time.label'),
			description: $i18n.t('settings.admin.models.builtinTools.time.description')
		},
		user_input: {
			label: $i18n.t('settings.admin.models.builtinTools.userInput.label'),
			description: $i18n.t('settings.admin.models.builtinTools.userInput.description')
		},
		memory: {
			label: $i18n.t('settings.admin.models.builtinTools.memory.label'),
			description: $i18n.t('settings.admin.models.builtinTools.memory.description'),
			enabled: $config?.features?.enable_memories
		},
		chats: {
			label: $i18n.t('settings.admin.models.builtinTools.chats.label'),
			description: $i18n.t('settings.admin.models.builtinTools.chats.description')
		},
		users: {
			label: $i18n.t('settings.admin.models.builtinTools.users.label'),
			description: $i18n.t('settings.admin.models.builtinTools.users.description')
		},
		notes: {
			label: $i18n.t('settings.admin.models.builtinTools.notes.label'),
			description: $i18n.t('settings.admin.models.builtinTools.notes.description'),
			enabled: $config?.features?.enable_notes
		},
		knowledge: {
			label: $i18n.t('settings.admin.models.builtinTools.knowledge.label'),
			description: $i18n.t('settings.admin.models.builtinTools.knowledge.description')
		},
		files: {
			label: $i18n.t('settings.admin.models.builtinTools.files.label'),
			description: $i18n.t('settings.admin.models.builtinTools.files.description')
		},
		channels: {
			label: $i18n.t('settings.admin.models.builtinTools.channels.label'),
			description: $i18n.t('settings.admin.models.builtinTools.channels.description'),
			enabled: $config?.features?.enable_channels
		},
		notifications: {
			label: $i18n.t('settings.admin.models.builtinTools.notifications.label'),
			description: $i18n.t('settings.admin.models.builtinTools.notifications.description'),
			enabled: $config?.features?.enable_user_webhooks
		},
		web_search: {
			label: $i18n.t('settings.admin.models.builtinTools.webSearch.label'),
			description: $i18n.t('settings.admin.models.builtinTools.webSearch.description'),
			enabled: $config?.features?.enable_web_search
		},
		image_generation: {
			label: $i18n.t('settings.admin.models.builtinTools.imageGeneration.label'),
			description: $i18n.t('settings.admin.models.builtinTools.imageGeneration.description'),
			enabled: $config?.features?.enable_image_generation
		},
		video_generation: {
			label: $i18n.t('settings.admin.models.builtinTools.videoGeneration.label'),
			description: $i18n.t('settings.admin.models.builtinTools.videoGeneration.description'),
			enabled: $config?.features?.enable_video_generation
		},
		code_interpreter: {
			label: $i18n.t('settings.admin.models.builtinTools.codeInterpreter.label'),
			description: $i18n.t('settings.admin.models.builtinTools.codeInterpreter.description'),
			enabled: $config?.features?.enable_code_interpreter
		},
		todos: {
			label: $i18n.t('settings.admin.models.builtinTools.todos.label'),
			description: $i18n.t('settings.admin.models.builtinTools.todos.description')
		},
		tasks: {
			label: $i18n.t('settings.admin.models.builtinTools.tasks.label'),
			description: $i18n.t('settings.admin.models.builtinTools.tasks.description'),
			enabled: $config?.features?.enable_tasks
		},
		canvas: {
			label: $i18n.t('settings.admin.models.builtinTools.canvas.label'),
			description: $i18n.t('settings.admin.models.builtinTools.canvas.description'),
			enabled: $config?.features?.enable_canvas
		},
		artifacts: {
			label: $i18n.t('settings.admin.models.builtinTools.artifacts.label'),
			description: $i18n.t('settings.admin.models.builtinTools.artifacts.description'),
			enabled: $config?.features?.enable_artifacts
		},
		automations: {
			label: $i18n.t('settings.admin.models.builtinTools.automations.label'),
			description: $i18n.t('settings.admin.models.builtinTools.automations.description'),
			enabled: $config?.features?.enable_automations
		},
		calendar: {
			label: $i18n.t('settings.admin.models.builtinTools.calendar.label'),
			description: $i18n.t('settings.admin.models.builtinTools.calendar.description'),
			enabled: $config?.features?.enable_calendar
		},
		subagents: {
			label: $i18n.t('settings.admin.models.builtinTools.subagents.label'),
			description: $i18n.t('settings.admin.models.builtinTools.subagents.description'),
			enabled: $config?.features?.enable_subagents
		},
		skills: {
			label: $i18n.t('settings.admin.models.builtinTools.skills.label'),
			description: $i18n.t('settings.admin.models.builtinTools.skills.description')
		},
		tools: {
			label: $i18n.t('settings.admin.models.builtinTools.tools.label'),
			description: $i18n.t('settings.admin.models.builtinTools.tools.description'),
			enabled: $config?.features?.enable_tools
		},
		models: {
			label: $i18n.t('settings.admin.models.builtinTools.models.label'),
			description: $i18n.t('settings.admin.models.builtinTools.models.description')
		}
	};

	// with File Context on, attached files go into the prompt instead
	$: allTools = (Object.keys(toolLabels ?? {}) as Array<keyof typeof toolLabels>).filter(
		(key) =>
			(toolLabels[key].enabled ?? true) &&
			(key === 'files'
				? (capabilities.file_upload ?? true) && !(capabilities.file_context ?? true)
				: (capabilities[key] ?? true))
	);

	export let builtinTools: Record<string, boolean> = {};
	export let capabilities: Record<string, boolean> = {};
	export let disabled = false;
	$: enabledTools = allTools.filter((key) => builtinTools[key] ?? key !== 'visualizations');

	const setBuiltinTool = (tool: keyof typeof toolLabels, checked: boolean) => {
		builtinTools = { ...builtinTools };
		if (tool === 'visualizations') {
			builtinTools[tool] = checked;
		} else if (checked) {
			delete builtinTools[tool];
		} else {
			builtinTools[tool] = false;
		}
	};
</script>

<!-- Previous labels retained for i18n extraction: {$i18n.t('Used in native function calling mode. Workspace settings and user permissions still apply.')} -->
{#if allTools.some((key) => $visibleControls[`model_editor.tools.${key}`])}
	<ModelSettingsSection
		label={$i18n.t('settings.admin.models.builtinTools.title')}
		description={$i18n.t(
			'Choose which built-in tools this model can use when Builtin Tools is enabled.'
		)}
	>
		<!-- Previous labels retained for i18n extraction:
		{$i18n.t('All allowed')}
		{$i18n.t('{{COUNT}} disabled')}
		{$i18n.t('{{COUNT}} of {{TOTAL}} enabled')}
		-->
		<span slot="summary" class="flex min-w-0 items-center gap-1 text-base-900 dark:text-base-100">
			<span class="min-w-0 truncate"
				>{enabledTools
					.slice(0, 3)
					.map((key) => toolLabels[key].label)
					.join(', ') || $i18n.t('None')}</span
			>
			{#if enabledTools.length > 3}<span class="shrink-0 text-base-500"
					>+{enabledTools.length - 3}</span
				>{/if}
		</span>
		<!-- Previous labels retained for i18n extraction:
		{$i18n.t('Search built-in tools')}
		{$i18n.t('Assistance')}
		{$i18n.t('Work')}
		-->
		<div class="grid grid-cols-1 gap-x-6 sm:grid-cols-2 lg:grid-cols-3">
			{#each allTools.filter((key) => $visibleControls[`model_editor.tools.${key}`]) as key}
				<ModelSettingToggle
					label={toolLabels[key].label}
					description={toolLabels[key].description}
					checked={builtinTools[key] ?? key !== 'visualizations'}
					{disabled}
					on:change={(e) => setBuiltinTool(key, e.detail)}
				/>
			{/each}
		</div>
	</ModelSettingsSection>
{/if}
