<script lang="ts">
	import { getAccessToken } from '$lib/stores/session';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import { toast } from 'svelte-sonner';

	import { onMount, getContext } from 'svelte';

	const i18n = getContext('i18n');

	import { getPromptById, updatePromptById } from '$lib/apis/prompts';
	export let id = '';

	import PromptEditor from '$lib/components/workspace/Prompts/PromptEditor.svelte';

	let prompt = null;
	let disabled = false;

	// Get prompt ID from route params
	$: promptId = id;

	const onSubmit = async (_prompt) => {
		const updatedPrompt = await updatePromptById(getAccessToken(), _prompt);
		if (updatedPrompt) {
			toast.success($i18n.t('Prompt updated successfully'));
			// Update local prompt state to reflect the new version
			prompt = {
				id: updatedPrompt.id,
				name: updatedPrompt.name,
				command: updatedPrompt.command,
				content: updatedPrompt.content,
				version_id: updatedPrompt.version_id,
				tags: updatedPrompt.tags,
				access_grants:
					updatedPrompt?.access_grants === undefined ? [] : updatedPrompt?.access_grants
			};
		}
		return updatedPrompt;
	};

	onMount(async () => {
		if (promptId) {
			const _prompt = await getPromptById(getAccessToken(), promptId).catch((error) => {
				toast.error(`${error}`);
				return null;
			});

			if (_prompt) {
				disabled = !_prompt.write_access ?? true;
				prompt = {
					id: _prompt.id,
					name: _prompt.name,
					command: _prompt.command,
					content: _prompt.content,
					version_id: _prompt.version_id,
					tags: _prompt.tags,
					access_grants: _prompt?.access_grants === undefined ? [] : _prompt?.access_grants
				};
			} else {
				goto('/workspace/prompts');
			}
		} else {
			goto('/workspace/prompts');
		}
	});
	import PageTitle from '$lib/components/common/PageTitle.svelte';
	import { WEBUI_NAME } from '$lib/stores';
</script>

<PageTitle title={(prompt?.name || $i18n.t('Prompt')) + ' / ' + $WEBUI_NAME} />

{#if prompt}
	<PromptEditor {prompt} {onSubmit} {disabled} edit />
{/if}
