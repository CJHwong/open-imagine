// The one list of model licenses. Settings shows all of it, the box shows a credit that must stand where things are made, and a download shows its limits.
// docs/reference/model-licenses.md holds the details. test_page_licenses.py fails when a model has no entry here.
// viggle_turbo and ltx_2_3 are no longer offered. Works made with them keep their license.
const HF = 'https://huggingface.co/', AWAY = 'the EU, the UK, South Korea or the USA', ACE = 'https://acemusic.ai';
const H3 = `${HF}MiniMaxAI/MiniMax-H3/blob/main/LICENSE`, QWEN = 'For research and evaluation only, not for commercial use.';
export const LICENSES = [
  {ids: ['qwen_image_2_1_turbo'], name: 'Qwen-Image-2.1-Turbo', terms: 'Qwen Research License', url: `${HF}Qwen/Qwen-Image-2.1-Turbo/blob/main/LICENSE`, rule: QWEN},
  {ids: ['qwen_image_2_1', 'viggle_turbo'], name: 'Qwen-Image-2.1', terms: 'Qwen Research License', url: `${HF}Qwen/Qwen-Image-2.1/blob/main/LICENSE`, rule: QWEN},
  {ids: ['minimax_h3_image'], name: 'MiniMax H3-Image', terms: 'MiniMax-H3-Image Community License', url: `${HF}MiniMaxAI/MiniMax-H3-Image/blob/main/LICENSE`, rule: `MiniMax H3-Image is not licensed for use in ${AWAY}. Its results may not be shown there.`, credit: 'Powered by MiniMax-H3-Image', limit: true},
  {ids: ['flux_2_klein'], name: 'FLUX.2 klein 9B', terms: 'FLUX Non-Commercial License', url: `${HF}black-forest-labs/FLUX.2-klein-base-9B`, rule: 'Not for commercial use.'},
  {ids: ['flux_3_klein'], name: 'FLUX3 Image Klein', terms: 'FLUX Kommunity License', url: `${HF}black-forest-labs/flux-3-image-klein/blob/main/LICENSE.md`, rule: 'It has its own terms. Read them before commercial use.'},
  {ids: ['krea_2'], name: 'Krea 2 Turbo', terms: 'Krea 2 Community License', url: `${HF}krea/Krea-2-Turbo`, rule: 'It has its own terms. Read them before commercial use.'},
  {ids: ['minimax_h3_flash', 'minimax_h3'], name: 'MiniMax H3', terms: 'MiniMax H3 Community License', url: H3, rule: `MiniMax H3 is not licensed for use in ${AWAY}. Its results may not be shown there.`, credit: 'Powered by MiniMax H3', limit: true},
  {ids: ['ltx_2_5', 'ltx_2_3'], name: 'LTX', terms: 'LTX-2.x Community License', url: `${HF}Lightricks/LTX-2.5`, rule: 'It has its own terms. Read them before commercial use.'},
  {ids: ['auk_flash', 'auk_base'], name: 'AuK', terms: 'MIT and Qwen Research License', url: `${HF}Qwen/Qwen2.5-Omni-3B/blob/main/LICENSE`, rule: 'For research and evaluation only, because one part of it comes from Qwen.'},
  {ids: ['drama_3'], name: 'Drama-3', terms: 'Fish Audio Community License', url: `${HF}mlx-community/fish-audio-drama-3-8bit/blob/main/LICENSE`, rule: 'Free for research and personal use. Commercial use has a revenue limit.', credit: 'Built with Fish Audio', site: 'https://fish.audio'},
  {ids: ['ace_music_v1_flash'], name: 'ACE Music v1 Flash', terms: 'ACE Music v1 Flash Community License', url: `${HF}ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE`, rule: 'Commercial use is allowed, with conditions for larger companies.', credit: 'ACE Music', site: ACE, beside: true},
  {ids: ['yue_2'], name: 'YuE2', terms: 'CC BY-NC 4.0', url: 'https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE', rule: 'A person may earn money with the results. A company needs its own license.'},
];
export const MORE = 'https://github.com/CJHwong/open-imagine/blob/main/docs/reference/model-licenses.md';
export const licenseOf = id => LICENSES.find(one => one.ids.includes(id));
/** Said before a download, for a model that some countries may not use. */
export const terms = id => { const one = licenseOf(id); return one?.limit ? one.rule : ''; };
