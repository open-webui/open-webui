import type { Token } from 'marked';
import type { FileEntry, MachineTarget } from '$lib/apis/machines';

export type OpenMachinePath = (
	target: MachineTarget,
	path: string,
	type: FileEntry['type']
) => void;

// A bare /word may be a slash command.
// Inline code delimits names containing spaces. In prose leave punctuation outside the link.
const absolutePath = /^(?:\/(?!\/)|[a-z]:[\\/])/i;
const appRoute =
	/^\/(?:(?:api|c|folders|notes|admin|auth|share|s|channels|teams|static|assets|settings)(?:\/|$)|workspace\/functions\/create\/?$)/;
// Capture the path so splitting keeps both the path and the surrounding text.
const prosePath =
	/(?:^|(?<=[\s("'“‘]))((?:\/(?!\/)|[a-z]:[\\/])[^\s<>"'“”‘’`()[\]{},;!?]+(?<![.:]))/i;
export const lineSuffix = /[:#]L?\d+(?:[:C]\d+)?(?:-L?\d+(?:[:C]\d+)?)?:?$/i;

export function isMachinePath(value: string) {
	if (!absolutePath.test(value) || appRoute.test(value)) return false;
	if (/[\x00-\x1f<>|*?]|\s(?:-|\/)|\/\/|(?:^|[\\/])\.\.(?:[\\/]|$)/.test(value)) return false;
	return (
		/[\\/]/.test(value.slice(1)) ||
		/\.\w+$/.test(value.replace(lineSuffix, '')) ||
		/^\/(?:home|tmp|var|etc|opt|mnt|usr|Users|root|Volumes|workspace|data)$/.test(value)
	);
}

export function linkMachinePaths(token: Token): Token[] {
	if (token.type !== 'text' || !/[\\/]/.test(token.raw)) return [token];

	const parts = token.raw.split(prosePath);
	if (parts.length === 1) return [token];
	return parts
		.map((raw, index) =>
			index % 2 && isMachinePath(raw)
				? { type: 'machinePath', raw, path: raw }
				: { ...token, raw, text: raw }
		)
		.filter((part) => part.raw);
}
