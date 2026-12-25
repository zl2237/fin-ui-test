<template>
  <!-- 改密是工具页：居中单卡，不带品牌区/装饰/署名（署名仅保留登录页一处） -->
  <div class="cp-page">
    <main class="form-panel">
      <div class="form-card">
        <div class="card-header">
          <h2 class="card-title">修改密码</h2>
          <p class="card-sub">
            {{ store.user?.must_change_password ? '首次登录请修改初始密码后继续使用' : '修改你的账户密码' }}
          </p>
        </div>

        <div v-if="store.user?.must_change_password" class="warning-banner">
          <el-icon><WarningFilled /></el-icon>
          <span>首次登录请修改初始密码后继续使用</span>
        </div>

        <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="onSubmit">
          <!-- 当前密码：主动改密必填（防止拿走会话的人改掉密码占号）；强制改密时不显示（刚登录已验证身份） -->
          <el-form-item v-if="!store.user?.must_change_password" label="当前密码" prop="current_password">
            <el-input v-model="form.current_password" type="password" show-password placeholder="输入当前密码以确认身份" :prefix-icon="Lock" size="large" />
          </el-form-item>
          <el-form-item label="新密码" prop="new_password">
            <el-input v-model="form.new_password" type="password" show-password placeholder="至少 8 位，含字母和数字" :prefix-icon="Lock" size="large" @keyup.enter="onSubmit" />
          </el-form-item>
          <el-form-item label="确认新密码" prop="confirm_password">
            <el-input v-model="form.confirm_password" type="password" show-password placeholder="请再次输入新密码" :prefix-icon="Lock" size="large" @keyup.enter="onSubmit" />
          </el-form-item>
          <el-button type="primary" native-type="submit" class="submit-btn" :loading="loading" size="large">
            确认修改
          </el-button>
        </el-form>

        <div v-if="!store.user?.must_change_password" class="back-hint">
          <el-button text @click="router.back()">← 返回</el-button>
        </div>
      </div>
    </main>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, type FormInstance, type FormRules } from 'element-plus'
import { Lock, WarningFilled } from '@element-plus/icons-vue'
import { useAppStore } from '@/stores'
import { authApi, setToken } from '@/api'

const router = useRouter()
const store = useAppStore()

const loading = ref(false)
const formRef = ref<FormInstance>()

const form = reactive({
  current_password: '',
  new_password: '',
  confirm_password: '',
})

const rules: FormRules = {
  current_password: [
    { required: true, message: '请输入当前密码', trigger: 'blur' },
  ],
  new_password: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    { min: 8, message: '密码至少 8 位', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (!value) return callback()
        if (!/[A-Za-z]/.test(value) || !/[0-9]/.test(value)) {
          return callback(new Error('密码必须同时包含字母和数字'))
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
  confirm_password: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (!value) return callback()
        if (value !== form.new_password) {
          return callback(new Error('两次输入的密码不一致'))
        }
        callback()
      },
      trigger: 'blur',
    },
  ],
}

async function onSubmit() {
  if (!formRef.value) return
  await formRef.value.validate(async (valid) => {
    if (!valid) return
    loading.value = true
    try {
      // 改密会作废旧令牌（令牌版本 +1），响应里带新令牌：先存新令牌再取用户信息
      const res = await authApi.changePassword(form.current_password, form.new_password)
      setToken(res.token)
      await store.loadUser()
      ElMessage.success('密码修改成功')
      router.replace('/')
    } catch (e: any) {
      ElMessage.error(e.message || '密码修改失败')
    } finally {
      loading.value = false
    }
  })
}
</script>

<style scoped>
/* 工具页：整页居中单卡，无品牌区无装饰；面板实底 + 发丝线，不留投影 */
.cp-page {
  min-height: 100vh;
  display: flex;
  background: var(--app-bg);
  overflow: hidden;
}

.form-panel {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--sp-6);
}
.form-card {
  width: 100%;
  max-width: 400px;
  padding: var(--sp-6) 28px;
  background: var(--app-card);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius);
  box-shadow: none;
}
.card-header {
  margin-bottom: var(--sp-5);
}
.card-title {
  font-size: var(--fs-xl);
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--app-text);
  margin: 0 0 6px;
}
.card-sub {
  font-size: var(--fs-md);
  line-height: var(--lh-md);
  color: var(--app-text-muted);
  margin: 0;
}
.warning-banner {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: var(--sp-5);
  padding: 10px 14px;
  background: var(--app-warn-bg);
  border: 1px solid var(--app-border);
  border-radius: var(--app-radius-sm);
  font-size: var(--fs-base);
  line-height: var(--lh-base);
  color: var(--app-warn-text);
}
/* 输入框 36px、按钮 38px：工具页只此一处，不依赖 size="large" 的 40px */
.form-card :deep(.el-input__wrapper) {
  min-height: 36px;
}
.submit-btn {
  width: 100%;
  height: 38px;
  margin-top: var(--sp-1);
  border-radius: var(--app-radius-sm);
  font-weight: 600;
  letter-spacing: 1px;
}
.back-hint {
  text-align: center;
  margin-top: var(--sp-2);
}

@media (max-width: 600px) {
  .form-panel {
    padding: var(--sp-5);
  }
}
</style>
