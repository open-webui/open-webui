<script>
	import { getAccessToken } from '$lib/stores/session';
	import { createEventDispatcher, getContext } from 'svelte';
	import { toast } from 'svelte-sonner';

	import { addNewMemory, updateMemoryById } from '$lib/apis/memories';
	import { settings } from '$lib/stores';

	import Modal from '$lib/components/common/Modal.svelte';
	import Spinner from '$lib/components/common/Spinner.svelte';
	import XMark from '$lib/components/icons/XMark.svelte';

	const dispatch = createEventDispatcher();

	export let show;
	export let memory = null;
	/** The folder a new memory is added to; null adds it for every chat. @type {string | null} */
	export let folderId = null;

	const i18n = getContext('i18n');

	let loading = false;
	let content = '';
	let type = 'user';
	let path = '';

	$: edit = !!memory?.id;
	$: if (show) {
		content = memory?.content ?? '';
		type = memory?.type ?? (folderId ? 'context' : 'user');
		path = memory?.path ?? '';
	}

	const submitHandler = async () => {
		loading = true;

		const res = await (
			edit
				? updateMemoryById(getAccessToken(), memory.id, content, type, path)
				: addNewMemory(getAccessToken(), content, type, path, folderId)
		).catch((error) => {
			toast.error(`${error}`);
			return null;
		});

		if (res) {
			toast.success(
				edit ? $i18n.t('Memory updated successfully') : $i18n.t('Memory added successfully')
			);
			show = false;
			dispatch('save');
		}

		loading = false;
	};
</script>

<Modal ariaLabel={edit ? $i18n.t('Edit Memory') : $i18n.t('Add Memory')} bind:show size="sm">
	<div>
		<div class=" flex justify-between dark:text-base-300 px-4 pt-3 pb-2">
			<div class="text-sm font-medium self-center">
				{#if edit}
					{$i18n.t('Edit Memory')}
				{:else}
					{$i18n.t('Add Memory')}
				{/if}
			</div>
			<button aria-label={$i18n.t('Close')} class="self-center" on:click={() => (show = false)}>
				<XMark className={'size-4'} />
			</button>
		</div>

		<div class="flex flex-col md:flex-row w-full px-4 pb-4 md:space-x-4 dark:text-base-200">
			<div class=" flex flex-col w-full sm:flex-row sm:justify-center sm:space-x-6">
				<form class="flex flex-col w-full" on:submit|preventDefault={submitHandler}>
					<div>
						<div class="flex w-full justify-between items-center mb-1.5">
							<div id="memory-type-label" class="text-xs text-base-500">{$i18n.t('Type')}</div>

							<button
								aria-labelledby="memory-type-label memory-type-state"
								type="button"
								class="text-xs text-base-700 dark:text-base-300"
								on:click={() => {
									type = type === 'user' ? 'context' : 'user';
								}}
							>
								<span id="memory-type-state"
									>{type === 'user' ? $i18n.t('User') : $i18n.t('Context')}</span
								>
							</button>
						</div>

						<textarea
							bind:value={content}
							class="bg-transparent w-full text-sm outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
							rows="6"
							style="resize: vertical;"
							aria-label={$i18n.t('Memory')}
							placeholder={type === 'user'
								? $i18n.t('Add a preference, fact, or instruction about you')
								: $i18n.t('Add durable context for future chats')}
						/>

						<div class="flex flex-col w-full mt-1.5">
							<label for="memory-path" class="mb-0.5 text-xs text-base-500">
								{$i18n.t('Path')}
								<span class={($settings?.highContrastMode ?? false) ? '' : 'opacity-50'}
									>({$i18n.t('optional')})</span
								>
							</label>

							<input
								id="memory-path"
								bind:value={path}
								class="w-full text-sm bg-transparent outline-hidden placeholder:text-base-300 dark:placeholder:text-base-700"
								placeholder={$i18n.t('Path')}
								autocomplete="off"
							/>
						</div>
					</div>

					<div class="flex justify-end pt-1 text-xs">
						<button
							class="flex h-7 shrink-0 items-center justify-center gap-1.5 rounded-lg bg-base-900 px-2.5 text-xs font-normal text-base-0 transition hover:bg-base-1000 disabled:opacity-60 dark:bg-base-100 dark:text-base-900 dark:hover:bg-base-0 disabled:cursor-not-allowed"
							type="submit"
							disabled={loading}
						>
							{#if edit}
								{$i18n.t('Update')}
							{:else}
								{$i18n.t('Add')}
							{/if}

							{#if loading}
								<span class="shrink-0">
									<Spinner className="size-3" />
								</span>
							{/if}
						</button>
					</div>
				</form>
			</div>
		</div>
	</div>
</Modal>
