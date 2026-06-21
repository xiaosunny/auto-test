pipeline {
  agent any

  options {
    timestamps()
  }

  parameters {
    choice(
      name: 'SUITE',
      choices: ['smoke', 'ci-gate', 'remote', 'local', 'two-tier', 'fault', 'full', 'core'],
      description: 'Configured suite from config/scenarios.yaml'
    )
  }

  stages {
    stage('Run DingoFS Cache IT') {
      steps {
        sh '''
          set -euo pipefail
          python3 tools/run_ci_suite.py \
            --controller config/controller_sunjj_32_16.yaml \
            --cluster config/clusters/sunjj_32_16_single_client.yaml \
            --scenarios config/scenarios.yaml \
            --suite "${SUITE}" \
            --run-id "${BUILD_TAG}"
        '''
      }
    }
  }

  post {
    always {
      archiveArtifacts(
        artifacts: [
          'output/runs/**/phases.json',
          'output/runs/**/run_summary.json',
          'output/runs/**/precheck.json',
          'output/runs/**/scenarios/**/*.json',
          'output/runs/**/legacy/**/*.json',
          'output/runs/**/legacy/**/allure-results/**',
          'output/runs/**/allure-results/**',
          'output/runs/**/allure-report/**'
        ].join(','),
        allowEmptyArchive: true,
        fingerprint: true
      )
    }
  }
}
