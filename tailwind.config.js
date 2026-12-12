import plugin from 'tailwindcss/plugin';
import typography from '@tailwindcss/typography';
import containerQueries from '@tailwindcss/container-queries';

/** @type {import('tailwindcss').Config} */
export default {
	darkMode: 'class',
	content: ['./src/**/*.{html,js,svelte,ts}'],
	theme: {
		extend: {
			typography: {
				DEFAULT: {
					css: {
						pre: false,
						code: false,
						'pre code': false,
						'code::before': false,
						'code::after': false
					}
				}
			},
			padding: {
				'safe-bottom': 'env(safe-area-inset-bottom)'
			},
			transitionProperty: {
				width: 'width'
			}
		}
	},
	plugins: [
		typography,
		containerQueries,
		// Built-in selector restyles the whole page in Safari; `:not(html)` outranks arbitrary variants
		plugin(({ matchVariant }) =>
			matchVariant(
				'group-focus-within',
				(_, { modifier }) =>
					`&:is(:where(.group${modifier ? `\\/${modifier}` : ''}:focus-within) *):not(html)`,
				{ values: { DEFAULT: '' } }
			)
		)
	]
};
