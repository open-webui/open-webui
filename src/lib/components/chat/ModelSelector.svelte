<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { pinnedModels, settings, user } from '$lib/stores';
	import { getContext } from 'svelte';
	import { toast } from 'svelte-sonner';
	import Selector from './ModelSelector/Selector.svelte';

	import { updateUserSettings } from '$lib/apis/users';
	import { resolveLocalizedModelName } from '$lib/utils/localizedContent';
	import equal from 'fast-deep-equal';
	import { getChatContext } from '$lib/components/chat/context';
	const { models } = getChatContext();

	const i18n = getContext('i18n');

	export let selectedModels = [''];
	export let onModelSelect: (models: string[]) => void = () => {};
	export let disabled = false;
	export let multipleEnabled = true;

	export let showSetDefault = true;
	export let triggerClassName = 'text-lg';
	export let className = undefined;
	export let placement: 'top' | 'bottom' | 'auto' = 'bottom';
	export let align: 'start' | 'end' = 'start';

	let compareModels = selectedModels.length > 1;
	let selector;

	export const open = () => selector?.open();

	const saveDefaultModel = async () => {
		const hasEmptyModel = selectedModels.filter((it) => it === '');
		if (hasEmptyModel.length) {
			toast.error($i18n.t('Choose a model before saving...'));
			return;
		}
		settings.set({ ...$settings, models: selectedModels });
		await updateUserSettings(getAccessToken(), { ui: { models: selectedModels } });

		toast.success($i18n.t('Default model updated'));
	};

	const pinModelHandler = async (modelId) => {
		settings.set({
			...$settings,
			pinnedModels: $pinnedModels.includes(modelId)
				? $pinnedModels.filter((id) => id !== modelId)
				: [...$pinnedModels, modelId]
		});
		await updateUserSettings(getAccessToken(), { ui: { pinnedModels: $settings.pinnedModels } });
	};

	$: if (selectedModels.length > 0 && ($models ?? []).length > 0) {
		const _selectedModels = selectedModels.map((model) =>
			model.startsWith('agent:') || ($models ?? []).map((m) => m.id).includes(model) ? model : ''
		);

		if (!equal(_selectedModels, selectedModels)) {
			selectedModels = _selectedModels;
		}
	}

	$: canCompare =
		multipleEnabled &&
		($user?.role === 'admin' || ($user?.permissions?.chat?.multiple_models ?? true));

	$: if (!canCompare && (compareModels || selectedModels.length > 1)) {
		compareModels = false;

		if (selectedModels.length > 1) {
			selectedModels = [selectedModels[0]];
			onModelSelect(selectedModels);
		}
	}

	$: if (canCompare && selectedModels.length > 1 && !compareModels) {
		compareModels = true;
	}
</script>

<div class="flex min-w-0 max-w-full flex-col items-start">
	<div class="flex min-w-0 max-w-full">
		<div class="min-w-0 max-w-full overflow-hidden">
			<div class="min-w-0 max-w-full">
				<Selector
					bind:this={selector}
					id="model"
					placeholder={$i18n.t('Select a model')}
					items={($models ?? []).map((model) => ({
						value: model.id,
						label: resolveLocalizedModelName(model, $i18n.language),
						model: model
					}))}
					{pinModelHandler}
					{className}
					{triggerClassName}
					{placement}
					{align}
					{showSetDefault}
					onSetDefault={saveDefaultModel}
					multipleEnabled={canCompare}
					{disabled}
					bind:compareEnabled={compareModels}
					bind:values={selectedModels}
					{onModelSelect}
				/>
			</div>
		</div>
	</div>
</div>
