<script lang="ts">
	import AppWindow from '$lib/components/icons/AppWindow.svelte';
	import Cpu from '$lib/components/icons/Cpu.svelte';
	import Database from '$lib/components/icons/Database.svelte';
	import Globe from '$lib/components/icons/Globe.svelte';
	import Grid from '$lib/components/icons/Grid.svelte';
	import Group from '$lib/components/icons/Group.svelte';
	import Lock from '$lib/components/icons/Lock.svelte';
	import MediaImage from '$lib/components/icons/MediaImage.svelte';
	import NetworkRight from '$lib/components/icons/NetworkRight.svelte';
	import Page from '$lib/components/icons/Page.svelte';
	import Puzzle from '$lib/components/icons/Puzzle.svelte';
	import Server from '$lib/components/icons/Server.svelte';
	import SettingsAlt from '$lib/components/icons/SettingsAlt.svelte';
	import SoundHigh from '$lib/components/icons/SoundHigh.svelte';
	import Spark from '$lib/components/icons/Spark.svelte';
	import Sparkles from '$lib/components/icons/Sparkles.svelte';
	import StatsUpSquare from '$lib/components/icons/StatsUpSquare.svelte';
	import Terminal from '$lib/components/icons/Terminal.svelte';

	import Users from '$lib/components/icons/Users.svelte';
	import UserGroup from '$lib/components/icons/UserGroup.svelte';
	import CodeBracket from '$lib/components/icons/CodeBracket.svelte';

	export let id: string;
	export let className = 'size-3.5';
	export let strokeWidth = '2';
</script>

{#if id === 'general'}
	<SettingsAlt {className} {strokeWidth} />
{:else if id === 'features'}
	<Grid {className} {strokeWidth} />
{:else if id === 'system-model'}
	<Sparkles {className} {strokeWidth} />
{:else if id === 'users'}
	<Users {className} {strokeWidth} />
{:else if id === 'groups'}
	<UserGroup {className} {strokeWidth} />
{:else if id === 'teams'}
	<Group {className} {strokeWidth} />
{:else if id === 'functions'}
	<CodeBracket {className} {strokeWidth} />
{:else if id === 'authentication'}
	<Lock {className} {strokeWidth} />
{:else if id === 'connections'}
	<Cpu {className} {strokeWidth} />
{:else if id === 'models'}
	<Spark {className} {strokeWidth} />
{:else if id === 'subagents'}
	<Group {className} {strokeWidth} />
{:else if id === 'analytics'}
	<StatsUpSquare {className} {strokeWidth} />
{:else if id === 'integrations'}
	<Puzzle {className} {strokeWidth} />
{:else if id === 'documents'}
	<Page {className} {strokeWidth} />
{:else if id === 'web'}
	<Globe {className} {strokeWidth} />
{:else if id === 'code-execution'}
	<Terminal {className} {strokeWidth} />
{:else if id === 'interface'}
	<AppWindow {className} {strokeWidth} />
{:else if id === 'audio'}
	<SoundHigh {className} {strokeWidth} />
{:else if id === 'images'}
	<MediaImage {className} {strokeWidth} />
{:else if id === 'pipelines'}
	<NetworkRight {className} {strokeWidth} />
{:else if id === 'db'}
	<Database {className} {strokeWidth} />
{:else if id === 'cluster'}
	<Server {className} {strokeWidth} />
{/if}
