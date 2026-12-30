// Each column is required. Stable IDs keep the selected option and the current
// feature independent of the language used to display them.
export const languages = ['zh', 'en', 'ja', 'ko'] as const
export type Language = (typeof languages)[number]
export type Line = readonly [zh: string, en: string, ja: string, ko: string]
export const names: Line = ['繁體中文', 'English', '日本語', '한국어']
export const countyNames = {
  keelung: ['基隆市', 'Keelung City', '基隆市', '지룽시'],
  taipei: ['臺北市', 'Taipei City', '台北市', '타이베이시'],
  newtaipei: ['新北市', 'New Taipei City', '新北市', '신베이시'],
  taoyuan: ['桃園市', 'Taoyuan City', '桃園市', '타오위안시'],
  hsinchu_city: ['新竹市', 'Hsinchu City', '新竹市', '신주시'],
  hsinchu_county: ['新竹縣', 'Hsinchu County', '新竹県', '신주현'],
  miaoli: ['苗栗縣', 'Miaoli County', '苗栗県', '먀오리현'],
  taichung: ['臺中市', 'Taichung City', '台中市', '타이중시'],
  changhua: ['彰化縣', 'Changhua County', '彰化県', '장화현'],
  nantou: ['南投縣', 'Nantou County', '南投県', '난터우현'],
  yunlin: ['雲林縣', 'Yunlin County', '雲林県', '윈린현'],
  chiayi_city: ['嘉義市', 'Chiayi City', '嘉義市', '자이시'],
  chiayi_county: ['嘉義縣', 'Chiayi County', '嘉義県', '자이현'],
  tainan: ['臺南市', 'Tainan City', '台南市', '타이난시'],
  kaohsiung: ['高雄市', 'Kaohsiung City', '高雄市', '가오슝시'],
  pingtung: ['屏東縣', 'Pingtung County', '屏東県', '핑둥현'],
  yilan: ['宜蘭縣', 'Yilan County', '宜蘭県', '이란현'],
  hualien: ['花蓮縣', 'Hualien County', '花蓮県', '화롄현'],
  taitung: ['臺東縣', 'Taitung County', '台東県', '타이둥현'],
  penghu: ['澎湖縣', 'Penghu County', '澎湖県', '펑후현'],
  kinmen: ['金門縣', 'Kinmen County', '金門県', '진먼현'],
  lienchiang: ['連江縣', 'Lienchiang County', '連江県', '롄장현'],
} satisfies Record<string, Line>
export type County = keyof typeof countyNames
const words = {
  engine: ['準備 3D 畫面','Starting the 3D viewer','3D 表示を準備中','3D 화면 준비 중'],
  baseMap: ['讀取地圖與材質','Loading map and materials','地図と素材を読み込み中','지도 및 재질 불러오는 중'],
  ground: ['建立附近地形','Building nearby terrain','周辺の地形を作成中','주변 지형 생성 중'],
  collision: ['確認可步行範圍','Checking walkable areas','歩ける範囲を確認中','이동 가능한 구역 확인 중'],
  drawing: ['繪製第一個街景畫面','Rendering the first view','最初の景色を描画中','첫 화면 그리는 중'],
  retry: ['重新載入','Try again','再読み込み','다시 시도'],
  relocated: ['原位置的地形無法載入，已移至附近可行走區域。','The requested terrain is unavailable. Moved to nearby safe ground.','指定地点を読み込めないため、近くの歩ける場所に移動しました。','지형을 불러오지 못해 근처의 이동 가능한 곳으로 옮겼습니다.'],
  degraded: ['部分地景未載入，可在已載入區域行走。','Some scenery is missing. You can walk in loaded areas.','一部の地形が未読込です。読み込んだ範囲を歩けます。','일부 지형을 불러오지 못했습니다. 로드된 구역에서는 걸을 수 있습니다.'],
  blocked: ['無法確認腳下地形，請重新載入或返回地圖。','Ground data is unavailable. Try again or return to the map.','足元の地形を確認できません。再読み込みするか地図に戻ってください。','지면을 확인할 수 없습니다. 다시 시도하거나 지도로 돌아가세요.'],
  standard: [
    '此版本沒有試驗區，已開啟一般樣區。',
    'Pilot data is unavailable. Showing the standard sample.',
    '試験エリアがないため、通常のサンプルを表示しています。',
    '시범 지역 자료가 없어 기본 샘플 지역을 표시합니다.',
  ],
  explore: ['探索台灣', 'Explore Taiwan', '台湾を巡る', '대만 둘러보기'],
  allTaiwan: ['全台地圖', 'Taiwan map', '台湾全図', '대만 지도'],
  findPlace: [
    '搜尋縣市或經緯度',
    'City, county or coordinates',
    '県・市名または緯度・経度',
    '시·현 이름 또는 좌표',
  ],
  find: ['搜尋', 'Search', '検索', '검색'],
  noMatch: [
    '找不到這個縣市',
    'No matching city or county',
    '該当する県・市がありません',
    '일치하는 시·현이 없습니다',
  ],
  ready: ['有 3D 樣區', '3D sample available', '3D サンプルあり', '3D 샘플 제공'],
  unavailable: ['尚未產生', 'Not yet generated', 'まだ生成されていません', '아직 생성되지 않음'],
  notCovered: [
    '此座標的地景尚未產生',
    'No 3D landscape has been generated here yet.',
    'この地点の3D地形はまだ生成されていません。',
    '이 위치의 3D 지형은 아직 생성되지 않았습니다.',
  ],
  enter: ['進入 3D 地景', 'Enter 3D view', '3Dで見る', '3D로 보기'],
  inset: [
    '離島行政界 · 比例各異',
    'Island boundaries · Varying scales',
    '離島の行政界・縮尺は個別',
    '도서 지역 행정 경계 · 축척 상이',
  ],
  north: ['北', 'North', '北', '북쪽'],
  resetMap: ['返回全台', 'Show all Taiwan', '全図に戻る', '전체 지도 보기'],
  mapError: [
    '無法載入地圖，請重新整理。',
    'Could not load the map. Please reload.',
    '地図を読み込めません。再読み込みしてください。',
    '지도를 불러올 수 없습니다. 새로고침하세요.',
  ],
  title: [
    '島處走走｜台灣 3D 地景',
    'Daochu · Explore Taiwan in 3D',
    'Daochu｜台湾を3Dで歩く',
    'Daochu · 3D로 걷는 대만',
  ],
  brand: ['島處走走', 'Daochu', 'Daochu', 'Daochu'],
  language: ['語言', 'Language', '言語', '언어'],
  walk: ['步行', 'Walk', '徒歩', '걷기'],
  fly: ['飛行', 'Fly', '飛行', '비행'],
  changeMode: [
    '切換步行與飛行',
    'Switch between walking and flying',
    '徒歩と飛行を切り替える',
    '걷기와 비행 전환',
  ],
  time: ['時段', 'Time of day', '時間帯', '시간대'],
  morning: ['早晨', 'Morning', '朝', '아침'],
  noon: ['中午', 'Noon', '昼', '한낮'],
  sunset: ['黃昏', 'Sunset', '夕暮れ', '해 질 녘'],
  night: ['夜晚', 'Night', '夜', '밤'],
  quality: ['畫質', 'Graphics quality', '画質', '화질'],
  low: ['低畫質', 'Low', '低画質', '저화질'],
  medium: ['中畫質', 'Medium', '標準画質', '표준 화질'],
  high: ['高畫質', 'High', '高画質', '고화질'],
  details: ['精細街區', 'Street detail', '街区の詳細', '상세 거리'],
  detailBusy: ['讀取街區中…', 'Loading streets…', '街区を読み込み中…', '거리 불러오는 중…'],
  trust: ['可信度', 'Confidence', '信頼度', '신뢰도'],
  key: [
    '橘色　推估高度\n藍色　有高度或樓層資料',
    'Orange · Estimated height\nBlue · Height or floor count on record',
    'オレンジ　高さを推定\n青　高さまたは階数の記録あり',
    '주황색　추정 높이\n파란색　높이 또는 층수 자료 있음',
  ],
  map: [
    '點選小地圖移動',
    'Select a spot on the map to move there',
    '地図上の移動先を選択',
    '지도에서 이동할 위치 선택',
  ],
  coordinates: ['緯度, 經度', 'Latitude, longitude', '緯度, 経度', '위도, 경도'],
  go: ['前往', 'Go', '移動', '이동'],
  invalid: [
    '請輸入有效的緯度和經度',
    'Enter a valid latitude and longitude.',
    '緯度と経度を正しく入力してください。',
    '올바른 위도와 경도를 입력하세요.',
  ],
  outside: [
    '座標超出樣區',
    'These coordinates are outside the sample area.',
    '指定した地点はサンプル範囲外です。',
    '입력한 위치는 샘플 지역 밖에 있습니다.',
  ],
  loading: ['正在載入地景…', 'Loading landscape…', '地形を読み込み中…', '지형 불러오는 중…'],
  lost: [
    '顯示卡連線中斷，等待 WebGL 恢復',
    'Graphics connection lost. Waiting for WebGL to recover…',
    '描画が中断しました。WebGL の復旧を待っています。',
    '그래픽 연결이 끊어졌습니다. WebGL 복구를 기다리는 중입니다.',
  ],
  failed: [
    '附近地景載入失敗，請重新整理或移到其他位置。',
    'Nearby scenery failed to load. Refresh or move to another location.',
    '周辺の地形を読み込めません。再読み込みするか、別の地点に移動してください。',
    '주변 지형을 불러오지 못했습니다. 새로고침하거나 다른 위치로 이동하세요.',
  ],
  fatal: [
    '無法開啟 3D 地景，請確認瀏覽器支援 WebGL 並重新整理。',
    'Could not open the 3D view. Check WebGL support and reload.',
    '3D 表示を開始できません。WebGL の対応状況を確認し、再読み込みしてください。',
    '3D 화면을 열 수 없습니다. WebGL 지원 여부를 확인하고 새로고침하세요.',
  ],
  partial: [
    '部分模型未能載入',
    'Some models could not be loaded.',
    '一部のモデルを読み込めませんでした。',
    '일부 모델을 불러오지 못했습니다.',
  ],
  tiles: ['瓦片 {n}', '{n} tiles', 'タイル {n} 枚', '타일 {n}개'],
  joystick: [
    '拖曳搖桿移動',
    'Drag the joystick to move',
    'スティックをドラッグして移動',
    '조이스틱을 드래그해 이동',
  ],
  help: [
    '拖曳轉向　WASD 移動　F 切換飛行　Q / E 升降　Shift 加速　H 隱藏介面',
    'Drag to look around　WASD Move　F Walk / fly　Q / E Down / up　Shift Speed up　H Hide controls',
    'ドラッグで視点変更　WASD 移動　F 飛行切替　Q / E 下降・上昇　Shift 加速　H 表示切替',
    '드래그 시점 전환　WASD 이동　F 비행 전환　Q / E 하강·상승　Shift 가속　H 화면 메뉴 숨기기',
  ],
  estimate: ['區域推估', 'Regional estimates', '地域ごとの推定値', '지역별 추정치'],
  town: ['一般建物', 'Building', '一般建築物', '일반 건물'],
  farm: ['農舍', 'Farmhouse', '農家住宅', '농가 주택'],
  tank: ['儲槽', 'Storage tank', '貯蔵タンク', '저장 탱크'],
  temple: ['廟宇', 'Temple', '寺廟', '사원'],
  factory: ['廠房', 'Factory', '工場', '공장'],
  school: ['校舍', 'School building', '校舎', '학교 건물'],
  public: ['大型建物', 'Large building', '大型建築物', '대형 건물'],
  station: ['車站', 'Station', '駅', '역'],
  type: ['依類型推估', 'Estimated from building type', '建物の種類から推定', '건물 유형으로 추정'],
  addressStats: ['政府門牌統計 · 政府資料開放授權第 1 版', 'Government address statistics · TW OGDL 1.0', '政府の住所統計 · TW OGDL 1.0', '정부 주소 통계 · TW OGDL 1.0'],
  infill: ['推估補建，未經實地確認', 'Estimated infill, not surveyed', '推定による補完・現地未確認', '추정 보완 건물 · 현장 미확인'],
  context: [
    '依街廓與鄰棟推估',
    'Estimated from nearby buildings',
    '街区と周辺の建物から推定',
    '주변 구역과 인접 건물을 바탕으로 추정',
  ],
  wsf_area: ['WSF 3D 區域推估', 'WSF 3D area estimate', 'WSF 3D による地域推定', 'WSF 3D 지역 추정치'],
  photo_lv: [
    '依精細層照片推估樓層',
    'Floor count estimated from photos',
    '写真から階数を推定',
    '사진에서 층수 추정',
  ],
  photo_h: [
    '依精細層照片推估高度',
    'Height estimated from photos',
    '写真から高さを推定',
    '사진에서 높이 추정',
  ],
  osm_lv: ['依 OSM 樓層推導', 'Derived from OSM floor count', 'OSM の階数から算出', 'OSM 층수로 계산'],
  osm_h: ['OSM 高度', 'OSM height', 'OSM の高さ', 'OSM 높이'],
  ov_h: ['Overture 高度', 'Overture height', 'Overture の高さ', 'Overture 높이'],
  ov_lv: [
    '依 Overture 樓層推導',
    'Derived from Overture floor count',
    'Overture の階数から算出',
    'Overture 층수로 계산',
  ],
  ghs_area: ['GHS 區域推估', 'GHS area estimate', 'GHS による地域推定', 'GHS 지역 추정치'],
  unknown: ['高度來源不詳', 'Height source unknown', '高さの出典不明', '높이 출처 미상'],
  bays: ['臨路開間推估數', 'Estimated street-facing bays', '道路側の推定区画数', '도로변 추정 구획 수'],
  clearance: [
    '下層架空或退縮（推估）',
    'Estimated open or recessed ground floor',
    '1階のピロティまたは後退を推定',
    '1층 필로티 또는 벽면 후퇴 추정',
  ],
  appearance: [
    '外觀推估，待補測',
    'Approximate exterior, pending survey',
    '外観は推定・現地未確認',
    '외관 추정 · 현장 확인 전',
  ],
} as const satisfies Record<string, Line>
export type Key = keyof typeof words
const storageKey = 'daochu.language'
function detect(value: string | null): Language | undefined {
  const code = value?.toLowerCase().split(/[-_]/)[0]
  return languages.find((id) => id === code)
}
function initial(): Language {
  const url = new URL(location.href)
  if (url.searchParams.has('lang')) return detect(url.searchParams.get('lang')) ?? 'en'
  try {
    const saved = detect(localStorage.getItem(storageKey))
    if (saved) return saved
  } catch {
    /* Storage can be disabled. */
  }
  return detect(navigator.language) ?? 'en'
}
export let lang = initial()
export const local = (line: Line) => line[languages.indexOf(lang)]
export const t = (key: Key) => local(words[key])
const listeners = new Set<() => void>()
export function translate(render: () => void) {
  listeners.add(render)
  render()
}
function update() {
  document.documentElement.lang = lang === 'zh' ? 'zh-Hant' : lang
  document.title = t('title')
  for (const render of listeners) render()
}
export function choose(code: string) {
  lang = detect(code) ?? 'en'
  try {
    localStorage.setItem(storageKey, lang)
  } catch {
    /* URL still works. */
  }
  const url = new URL(location.href)
  url.searchParams.set('lang', lang)
  history.replaceState(history.state, '', url)
  update()
}
update()
export function languageControl(select: HTMLSelectElement) {
  languages.forEach((id, i) => select.add(new Option(names[i], id)))
  select.onchange = () => {
    choose(select.value)
    select.blur()
  }
  translate(() => {
    select.value = lang
    select.setAttribute('aria-label', t('language'))
  })
}
const types = [
  'town',
  'farm',
  'tank',
  'temple',
  'factory',
  'school',
  'public',
  'station',
] as const satisfies Key[]
const methods = [
  'type',
  'context',
  'wsf_area',
  'photo_lv',
  'photo_h',
  'osm_lv',
  'osm_h',
  'ov_h',
  'ov_lv',
  'ghs_area',
] as const satisfies Key[]
export type Feature = {
  building_id: string
  addressCounty?: County
  source: string
  source_date: string
  building_type: string
  height_m: number
  height_source: string
  bays: number
  clearance: number
}
export function building(f: Feature) {
  return [
    f.building_id,
    f.source === 'estimated' ? t('infill') : `${f.source} ${f.source_date}`,
    `${t(types.find((k) => k === f.building_type) ?? 'town')} · ${f.height_m} m`,
    f.source === 'estimated' ? t('context') : t(methods.find((k) => k === f.height_source) ?? 'unknown'),
    f.bays && `${t('bays')} · ${f.bays}`,
    f.clearance && t('clearance'),
    t('appearance'),
    f.addressCounty && `${local(countyNames[f.addressCounty])} ${t('addressStats')}`,
  ]
    .filter(Boolean)
    .join('\n')
}
