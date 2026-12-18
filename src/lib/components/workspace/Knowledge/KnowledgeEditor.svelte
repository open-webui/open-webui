<script>
	import { getAccessToken } from '$lib/stores/session';
	import { getPageContext } from '$lib/utils/page';
	const { goto } = getPageContext();

	import { toast } from 'svelte-sonner';

	import { getContext } from 'svelte';
	const i18n = getContext('i18n');

	import { user } from '$lib/stores';
	import { createNewKnowledge, updateKnowledgeById } from '$lib/apis/knowledge';

	import AccessControl from '../common/AccessControl.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	import ChevronRight from '$lib/components/icons/ChevronRight.svelte';

	export let modal = false;
	export let edit = false;
	/** @type {{ id: string; name: string; description: string; access_grants?: any[]; meta?: any } | null} */
	export let knowledge = null;
	/** @type {() => void | Promise<void>} */
	export let onBack = () => goto('/workspace/knowledge');
	/** @type {(knowledge: { id: string; name: string; description: string; meta?: any; access_grants?: any[] }) => void | Promise<void>} */
	export let onSaved = (knowledge) => goto(`/workspace/knowledge/${knowledge.id}`);

	let loading = false;

	let name = knowledge?.name ?? '';
	let description = knowledge?.description ?? '';
	/** @type {{ id?: string; principal_type: 'user' | 'group'; principal_id: string; permission: 'read' | 'write' }[]} */
	let accessGrants = [];
	let showAdvanced = false;
	/** @type {number | undefined} */
	let maxFileCount = knowledge?.meta?.max_file_count || undefined;
	/** @type {number | undefined} */
	let maxFileSize = knowledge?.meta?.max_file_size || undefined;

	const submitHandler = async () => {
		if (loading) return;
		if (name.trim() === '' || description.trim() === '') {
			toast.error($i18n.t('Please fill in all fields.'));
			return;
		}

		loading = true;
		const meta = {
			max_file_count: maxFileCount ?? null,
			max_file_size: maxFileSize ?? null
		};
		try {
			const res =
				edit && knowledge
					? await updateKnowledgeById(getAccessToken(), knowledge.id, {
							name,
							description,
							meta
						})
					: await createNewKnowledge(getAccessToken(), name, description, accessGrants, meta);
			if (res) {
				// Preserve the dynamic creation message for i18n extraction: $i18n.t('Knowledge created successfully.')
				toast.success($i18n.t(edit ? 'Saved' : 'Knowledge created successfully.'));
				await onSaved(res);
			}
		} catch (error) {
			toast.error(`${error}`);
		} finally {
			loading = false;
		}
	};
</script>

<div class="w-full max-h-full">
	{#if modal}
		<div class="flex justify-between items-center dark:text-base-100 px-4 pt-3 pb-2">
			<h3 class="text-sm font-medium">
				{$i18n.t(edit ? 'Settings' : 'Create a knowledge base')}
			</h3>
			<button
				class="self-center shrink-0 ms-2"
				aria-label={$i18n.t('Close')}
				type="button"
				on:click={() => {
					onBack();
				}}
			>
				<XMark className="size-4" />
			</button>
		</div>
	{:else}
		<button
			class="flex space-x-1"
			on:click={() => {
				onBack();
			}}
		>
			<div class=" self-center">
				<svg
					xmlns="http://www.w3.org/2000/svg"
					viewBox="0 0 20 20"
					fill="currentColor"
					class="w-4 h-4"
				>
					<path
						fill-rule="evenodd"
						d="M17 10a.75.75 0 01-.75.75H5.612l4.158 3.96a.75.75 0 11-1.04 1.08l-5.5-5.25a.75.75 0 010-1.08l5.5-5.25a.75.75 0 111.04 1.08L5.612 9.25H16.25A.75.75 0 0117 10z"
						clip-rule="evenodd"
					/>
				</svg>
			</div>
			<div class=" self-center font-normal text-sm">{$i18n.t('Back')}</div>
		</button>
	{/if}

	<form
		class="flex flex-col {modal ? 'px-4 pb-3' : 'max-w-lg mx-auto mt-10 mb-10'}"
		on:submit|preventDefault={() => {
			submitHandler();
		}}
	>
		<div class="w-full flex flex-col {modal ? '' : 'justify-center'}">
			{#if !modal}
				<div class=" text-2xl font-normal mb-2.5">
					{$i18n.t(edit ? 'Settings' : 'Create a knowledge base')}
				</div>
			{/if}

			<div class="w-full flex flex-col gap-2.5">
				<div class="w-full">
					<label
						for="knowledge-name"
						class="block {modal ? 'text-xs text-base-500' : 'text-sm'} mb-2"
					>
						{$i18n.t('What are you working on?')}
					</label>

					<div class="w-full mt-1">
						<input
							id="knowledge-name"
							class={modal
								? 'w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700'
								: 'w-full rounded-lg py-2 px-4 text-sm bg-base-50 dark:text-base-300 dark:bg-base-850 outline-hidden'}
							type="text"
							bind:value={name}
							placeholder={$i18n.t('Name your knowledge base')}
							required
						/>
					</div>
				</div>

				<div>
					<label
						for="knowledge-description"
						class="block {modal ? 'text-xs text-base-500' : 'text-sm'} mb-2"
					>
						{$i18n.t('What are you trying to achieve?')}
					</label>

					<div class="w-full mt-1">
						<textarea
							id="knowledge-description"
							class={modal
								? 'w-full resize-none text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700'
								: 'w-full resize-none rounded-lg py-2 px-4 text-sm bg-base-50 dark:text-base-300 dark:bg-base-850 outline-hidden'}
							rows={modal ? 6 : 4}
							bind:value={description}
							placeholder={$i18n.t('Describe your knowledge base and objectives')}
							required
						></textarea>
					</div>
				</div>
			</div>
		</div>

		{#if !edit}
			<div class="mt-2">
				<AccessControl
					bind:accessGrants
					accessRoles={['read', 'write']}
					share={$user?.permissions?.sharing?.knowledge || $user?.role === 'admin'}
					sharePublic={$user?.permissions?.sharing?.public_knowledge || $user?.role === 'admin'}
					shareUsers={($user?.permissions?.access_grants?.allow_users ?? true) ||
						$user?.role === 'admin'}
					allowGroups={($user?.permissions?.access_grants?.allow_groups ?? true) ||
						$user?.role === 'admin'}
				/>
			</div>
		{/if}

		<button
			type="button"
			class="flex items-center gap-1 text-xs text-base-500 dark:text-base-400 hover:text-base-700 dark:hover:text-base-200 transition mt-3 self-start"
			aria-expanded={showAdvanced}
			aria-controls="knowledge-advanced"
			on:click={() => (showAdvanced = !showAdvanced)}
		>
			<ChevronRight className={`size-3 transition-transform ${showAdvanced ? 'rotate-90' : ''}`} />
			{$i18n.t('Advanced')}
		</button>

		{#if showAdvanced}
			<div id="knowledge-advanced" class="mt-3 space-y-3">
				<div class="grid grid-cols-1 sm:grid-cols-2 gap-3">
					<div>
						<label for="knowledge-max-file-count" class="block text-xs text-base-500 mb-2">
							{$i18n.t('File count limit')}
						</label>
						<input
							id="knowledge-max-file-count"
							type="number"
							min="1"
							step="1"
							class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
							placeholder={$i18n.t('Use global setting')}
							bind:value={maxFileCount}
						/>
						<p class="mt-1 text-xs text-base-500">{$i18n.t('Maximum total files.')}</p>
					</div>
					<div>
						<label for="knowledge-max-file-size" class="block text-xs text-base-500 mb-2"
							>{$i18n.t('File size limit (MB)')}</label
						>
						<input
							id="knowledge-max-file-size"
							type="number"
							min="1"
							step="1"
							class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
							placeholder={$i18n.t('Use global setting')}
							bind:value={maxFileSize}
						/>
						<p class="mt-1 text-xs text-base-500">{$i18n.t('Maximum size per file.')}</p>
					</div>
				</div>
				<p class="text-xs text-base-500">
					{$i18n.t('Global limits always apply.')}
				</p>
			</div>
		{/if}

		<div class="flex justify-end {modal ? 'pt-3 gap-2' : 'mt-2'}">
			{#if modal}
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal text-base-600 transition hover:bg-base-100 hover:text-base-900 disabled:opacity-60 dark:text-base-400 dark:hover:bg-base-850 dark:hover:text-base-0"
					type="button"
					on:click={() => {
						onBack();
					}}
				>
					{$i18n.t('Cancel')}
				</button>
			{/if}

			<div>
				<button
					class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg px-2.5 text-xs font-normal transition disabled:opacity-60 disabled:cursor-not-allowed {modal
						? 'bg-base-900 text-base-0 hover:bg-base-1000 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0'
						: 'bg-base-50 hover:bg-base-100 dark:bg-base-850 dark:hover:bg-base-800'}"
					type="submit"
					disabled={loading}
				>
					<!-- Preserve the dynamic creation label for i18n extraction: {$i18n.t('Create Knowledge')} -->
					<div class=" self-center font-normal">{$i18n.t(edit ? 'Save' : 'Create Knowledge')}</div>

					{#if loading}
						<div class="shrink-0">
							<Spinner className="size-3" />
						</div>
					{/if}
				</button>
			</div>
		</div>
	</form>
</div>
