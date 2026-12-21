<script setup>
import { computed } from 'vue'
import {
  ArrowRight, ArrowUpRight, Box, CircleAlert, FileText,
  FolderOpen, Image, Layers3, Plus, ScanLine, Video,
} from '@lucide/vue'
import demoImage from '../demo/images/gears.jpg'
import LucianEmpty from './LucianEmpty.vue'
import LucianFileDrop from './LucianFileDrop.vue'
import LucianMetric from './LucianMetric.vue'
import LucianProgress from './LucianProgress.vue'
import { mediaUrl } from './bridge.js'

const props = defineProps({
  project: Object,
  recent: Array,
  busy: Boolean,
  progress: Number,
})
const emit = defineEmits(['open', 'yaml', 'create', 'demo', 'navigate', 'path', 'sample', 'drop'])
const gearBoxes = [
  { left: '2.9%', top: '4%', width: '34.8%', height: '31.4%' },
  { left: '28.4%', top: '16.4%', width: '38.3%', height: '37.5%' },
  { left: '46.3%', top: '42.8%', width: '46.7%', height: '53.9%' },
]
const metrics = computed(() => props.project ? [
  [Image, '图片', props.project.total],
  [Box, '标注框', props.project.boxes],
  [Layers3, '类别', props.project.classes.length],
  [CircleAlert, '质检问题', props.project.issueCount ?? props.project.invalid],
] : [])
const completion = computed(() => props.project?.total
  ? Math.round(100 * (props.project.annotated + (props.project.negative ?? 0)) / props.project.total)
  : 0)
const splitLabels = { train: '训练集', val: '验证集', test: '测试集' }
const status = { annotated: '已标注', missing: '缺少标签', empty: '空标签', invalid: '异常', negative: '无目标' }

function drop(event) {
  if (event.dataTransfer.files.length) emit('drop', Array.from(event.dataTransfer.files))
}
</script>

<template>
  <div v-if="!project" class="overview">
    <section class="welcome panel" @dragover.prevent @drop.prevent="drop">
      <div class="welcome-content">
        <h1>视觉检测<br>工作台</h1>
        <p>打开 YOLO 数据集，或从图片创建新项目。</p>
        <LucianFileDrop class="overview-drop" compact full-width title="打开数据集文件夹" description="也可拖入文件夹或 YAML"
          :busy="busy" :progress="progress" @pick="emit('open')" @drop="emit('drop', $event)" />
        <div class="welcome-actions">
          <button class="button" :disabled="busy" @click="emit('yaml')"><FileText :size="17" /> 打开 YAML</button>
          <button class="button" :disabled="busy" @click="emit('create')"><Plus :size="15" /> 新建数据集</button>
        </div>
      </div>
      <button class="demo" :disabled="busy" @click="emit('demo')">
        <span class="demo-bar"><span><ScanLine :size="16" /> 齿轮检测</span><span>打开示例 <ArrowUpRight :size="14" /></span></span>
        <span class="demo-image">
          <img :src="demoImage" alt="已标注的三枚齿轮">
          <span v-for="(box, index) in gearBoxes" :key="index" class="demo-box" :style="box"><b>gear</b></span>
        </span>
        <span class="demo-footer"><span class="mono">gears.jpg</span><span>3 个标注框</span></span>
      </button>
    </section>
    <div class="overview-bottom">
      <section class="panel overview-card">
        <h2>最近打开</h2>
        <LucianEmpty v-if="!recent.length" compact title="暂无最近项目" description="打开过的数据集会显示在这里。" />
        <button v-for="entry in recent" :key="entry.path" class="overview-link" :disabled="busy" @click="emit('path', entry.path)">
          <span class="icon-tile"><FolderOpen :size="18" /></span>
          <span class="overview-link-label"><strong>{{ entry.name }}</strong><small :title="entry.path">{{ entry.path }}</small></span>
          <ArrowUpRight class="row-arrow" :size="16" />
        </button>
      </section>
      <section class="panel overview-card">
        <h2>快速操作</h2>
        <button class="overview-link" @click="emit('navigate', 'video')">
          <span class="icon-tile"><Video :size="18" /></span>
          <span class="overview-link-label"><strong>视频截帧</strong><small>从本地视频提取图片</small></span>
          <ArrowRight class="row-arrow" :size="16" />
        </button>
        <button class="overview-link" @click="emit('navigate', 'recognition')">
          <span class="icon-tile"><ScanLine :size="18" /></span>
          <span class="overview-link-label"><strong>模型识别</strong><small>用 YOLO 模型检测图片或视频</small></span>
          <ArrowRight class="row-arrow" :size="16" />
        </button>
      </section>
    </div>
  </div>
  <div v-else class="overview">
    <div class="page-heading project-heading">
      <div>
        <h1>{{ project.name }}</h1>
        <button class="text-button project-path" @click="emit('path', project.root, true)"><FolderOpen :size="15" /> <span>{{ project.root }}</span></button>
      </div>
      <button class="button primary" @click="emit('navigate', 'annotation')"><ArrowRight :size="16" /> 进入标注</button>
    </div>
    <div class="metric-grid">
      <LucianMetric v-for="[icon, label, value] in metrics" :key="label" :label="label" :value="value.toLocaleString()">
        <template #icon><component :is="icon" :size="16" aria-hidden="true" /></template>
      </LucianMetric>
    </div>
    <div class="project-grid">
      <section class="panel sample-panel">
        <div class="section-heading"><h2>图片预览</h2><button class="text-button" @click="emit('navigate', 'annotation')">查看全部 <ArrowUpRight :size="14" /></button></div>
        <div v-if="project.samples.length" class="sample-grid">
          <button v-for="sample in project.samples.slice(0, 8)" :key="sample.id" class="sample-tile" @click="emit('sample', sample.id)">
            <span class="sample-image"><img v-if="sample.width && sample.height" :src="mediaUrl(sample.path)" loading="lazy" :alt="sample.name"><Image v-else :size="22" /></span>
            <strong :title="sample.name">{{ sample.name }}</strong>
            <small>{{ status[sample.status] ?? sample.status }}<span v-if="sample.boxCount"> · {{ sample.boxCount }} 框</span></small>
          </button>
        </div>
        <LucianEmpty v-else title="当前数据集没有图片" action="查看质检" @action="emit('navigate', 'quality')" />
      </section>
      <section class="panel project-details">
        <h2>标注进度</h2>
        <strong class="completion">{{ completion }}%</strong>
        <LucianProgress :value="completion" :complete="completion === 100" aria-label="标注进度" />
        <p class="muted">{{ project.annotated }} 张已标注<span v-if="project.negative"> · {{ project.negative }} 张无目标</span></p>
        <div v-if="project.classes.length" class="project-subsection">
          <h2>类别</h2>
          <div class="class-list"><span v-for="label in project.classes" :key="label">{{ label }}</span></div>
        </div>
        <div v-if="Object.keys(project.splits || {}).length" class="project-subsection">
          <h2>数据集划分</h2>
          <div v-for="(count, split) in project.splits" :key="split" class="split-row"><span>{{ splitLabels[split] || split }}</span><span class="mono">{{ count }}</span></div>
        </div>
        <button class="text-button" @click="emit('navigate', 'quality')"><ArrowUpRight :size="15" /> 查看质检</button>
      </section>
    </div>
  </div>
</template>
