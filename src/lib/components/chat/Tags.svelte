<script>
	import { getAccessToken } from '$lib/stores/session';
	import {
		addTagById,
		deleteTagById,
		getAllTags,
		getTagsById,
		updateChatById
	} from '$lib/apis/chats';
	import { tags as _tags } from '$lib/stores';
	import { createEventDispatcher, onMount } from 'svelte';

	const dispatch = createEventDispatcher();

	import Tags from '../common/Tags.svelte';
	import { toast } from 'svelte-sonner';

	export let chatId = '';
	export let disabled = false;
	let tags = [];

	const getTags = async () => {
		return await getTagsById(getAccessToken(), chatId).catch(async (error) => {
			return [];
		});
	};

	const addTag = async (tagName) => {
		const res = await addTagById(getAccessToken(), chatId, tagName).catch(async (error) => {
			toast.error(`${error}`);
			return null;
		});
		if (!res) {
			return;
		}

		tags = await getTags();
		await updateChatById(getAccessToken(), chatId, {
			tags: tags
		});

		await _tags.set(await getAllTags(getAccessToken()));
		dispatch('add', {
			name: tagName
		});
	};

	const deleteTag = async (tagName) => {
		const res = await deleteTagById(getAccessToken(), chatId, tagName);
		tags = await getTags();
		await updateChatById(getAccessToken(), chatId, {
			tags: tags
		});

		await _tags.set(await getAllTags(getAccessToken()));
		dispatch('delete', {
			name: tagName
		});
	};

	onMount(async () => {
		if (chatId) {
			tags = await getTags();
		}
	});
</script>

<Tags
	{tags}
	{disabled}
	suggestionTags={$_tags ?? []}
	on:delete={(e) => {
		deleteTag(e.detail);
	}}
	on:add={(e) => {
		addTag(e.detail);
	}}
/>
