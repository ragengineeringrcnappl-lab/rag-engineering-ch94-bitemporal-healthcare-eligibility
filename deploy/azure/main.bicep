// Chapter 94 - Azure deployment sketch (Container Apps, PostgreSQL Flexible Server, Azure OpenAI).
// STATUS: NOT VALIDATED. The authoring environment had no Azure CLI, so `az bicep build` was not run.
// Run `az bicep build --file deploy/azure/main.bicep` before using this template.

@description('Short prefix for resource names (lowercase letters and digits).')
@minLength(3)
@maxLength(12)
param namePrefix string = 'ch94elig'

param location string = resourceGroup().location

@description('Container image for the backend (used by control-plane and data-plane). Push chapter94-backend to your registry first.')
param backendImage string

@description('Container image for the React/nginx UI.')
param frontendImage string

@description('PostgreSQL administrator login.')
param pgAdminLogin string = 'chapter94admin'

@secure()
@description('PostgreSQL administrator password. Supply at deployment time; never commit it.')
param pgAdminPassword string

@secure()
@description('Secret used to derive the key encryption key for member identifiers.')
param keyEncryptionSecret string

@secure()
@description('Secret that signs bearer tokens issued by the control plane.')
param identitySecret string

@description('Deploy the Azure OpenAI chat deployment and set FF_AZURE_CHAT_ENABLED=true.')
param enableAzureChat bool = false

@description('Set FF_AZURE_EMBEDDINGS_ENABLED=true and use text-embedding-3-large.')
param enableAzureEmbeddings bool = true

var suffix = uniqueString(resourceGroup().id)
var pgName = '${namePrefix}-pg-${suffix}'
var aoaiName = '${namePrefix}-aoai-${suffix}'
var envName = '${namePrefix}-env-${suffix}'
var logName = '${namePrefix}-log-${suffix}'

resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: logName
  location: location
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: pgName
  location: location
  sku: {
    name: 'Standard_B1ms'
    tier: 'Burstable'
  }
  properties: {
    version: '17'
    administratorLogin: pgAdminLogin
    administratorLoginPassword: pgAdminPassword
    storage: { storageSizeGB: 32 }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
  }
}

// pgvector must be allow-listed before CREATE EXTENSION vector runs (schema.sql).
resource pgVector 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: {
    value: 'VECTOR'
    source: 'user-override'
  }
}

resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'chapter94'
  properties: {
    charset: 'UTF8'
    collation: 'en_US.utf8'
  }
}

// Restrict to Azure-internal traffic. Tighten further with a VNet for production.
resource pgAllowAzure 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = {
  parent: pg
  name: 'allow-azure-services'
  properties: {
    startIpAddress: '0.0.0.0'
    endIpAddress: '0.0.0.0'
  }
}

resource aoai 'Microsoft.CognitiveServices/accounts@2024-10-01' = {
  name: aoaiName
  location: location
  kind: 'OpenAI'
  sku: { name: 'S0' }
  properties: {
    customSubDomainName: aoaiName
    publicNetworkAccess: 'Enabled'
  }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = if (enableAzureEmbeddings) {
  parent: aoai
  name: 'text-embedding-3-large'
  sku: {
    name: 'Standard'
    capacity: 50
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'text-embedding-3-large'
      version: '1'
    }
  }
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2024-10-01' = if (enableAzureChat) {
  parent: aoai
  name: 'chat-answerer'
  sku: {
    name: 'Standard'
    capacity: 10
  }
  properties: {
    model: {
      format: 'OpenAI'
      name: 'gpt-4o-mini'
      version: '2024-07-18'
    }
  }
  dependsOn: [ embeddingDeployment ]
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

var databaseUrl = 'postgresql://${pgAdminLogin}:${pgAdminPassword}@${pg.properties.fullyQualifiedDomainName}:5432/chapter94?sslmode=require'

resource control 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-control'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 8001, transport: 'auto' }
      secrets: [
        { name: 'database-url', value: databaseUrl }
        { name: 'identity-secret', value: identitySecret }
      ]
    }
    template: {
      containers: [
        {
          name: 'control-plane'
          image: backendImage
          command: [ 'uvicorn', 'app.control_plane.api:app', '--host', '0.0.0.0', '--port', '8001' ]
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'IDENTITY_SECRET', secretRef: 'identity-secret' }
          ]
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

resource data 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-data'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: false, targetPort: 8000, transport: 'auto' }
      secrets: [
        { name: 'database-url', value: databaseUrl }
        { name: 'identity-secret', value: identitySecret }
        { name: 'key-encryption-secret', value: keyEncryptionSecret }
        { name: 'aoai-key', value: aoai.listKeys().key1 }
      ]
    }
    template: {
      containers: [
        {
          name: 'data-plane'
          image: backendImage
          command: [ 'uvicorn', 'app.data_plane.api:app', '--host', '0.0.0.0', '--port', '8000' ]
          env: [
            { name: 'DATABASE_URL', secretRef: 'database-url' }
            { name: 'IDENTITY_SECRET', secretRef: 'identity-secret' }
            { name: 'KEY_ENCRYPTION_SECRET', secretRef: 'key-encryption-secret' }
            { name: 'FF_AZURE_EMBEDDINGS_ENABLED', value: string(enableAzureEmbeddings) }
            { name: 'FF_AZURE_CHAT_ENABLED', value: string(enableAzureChat) }
            { name: 'AZURE_OPENAI_ENDPOINT', value: aoai.properties.endpoint }
            { name: 'AZURE_OPENAI_API_KEY', secretRef: 'aoai-key' }
            { name: 'AZURE_OPENAI_EMBEDDING_DEPLOYMENT', value: 'text-embedding-3-large' }
            { name: 'EMBEDDING_DIMENSIONS', value: '1536' }
          ]
          resources: { cpu: json('1'), memory: '2Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

resource frontend 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${namePrefix}-ui'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: { external: true, targetPort: 80, transport: 'auto' }
    }
    template: {
      containers: [
        {
          name: 'ui'
          image: frontendImage
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
    }
  }
}

output controlUrl string = 'https://${control.properties.configuration.ingress.fqdn}'
output uiUrl string = 'https://${frontend.properties.configuration.ingress.fqdn}'
output postgresHost string = pg.properties.fullyQualifiedDomainName
