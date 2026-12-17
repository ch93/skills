---
name: springboot-i18n
description: 'Spring Boot 多模块项目后端国际化（i18n）配置助手。处理国际化新增、修改、扫描、统查与翻译；默认同步维护 zh_CN、en_US、zh_TW，其中 zh_TW 必须通过 Python OpenCC 从 zh_CN 批量派生。'
---

# Spring Boot 多模块项目国际化指南

## 使用场景
在大型多模块微服务或单体架构中，模块通常是可插拔式的。新增一个模块后，主程序需要自动扫描并加载该模块下的国际化文件，而无需修改主配置文件。
由于 Spring Boot 默认的 `basename` 不支持 `classpath*:` 这种跨模块通配符扫描，本指南提供了一套覆盖默认 `MessageSource` Bean 的动态扫描方案。

## 默认原则

1. 所有面向用户的运行时文案改动，默认同步维护 `zh_CN`、`en_US`、`zh_TW` 三套语言包；不得将任何一种语言留作后续待办。
2. `zh_TW` 必须从同轮更新后的 `zh_CN` 通过 Python OpenCC 脚本批量派生，不手工并行维护。
3. 日常整改顺序固定为：先完成 `zh_CN` key 建模与代码替换，再补齐 `en_US`，最后在同一轮执行脚本覆盖生成 `zh_TW`。
4. 每次改动代码或语言包时，都要检查对应 key 的三语文件、占位符和 key 集是否一致。
5. `mapgis-common-core` 固定维护 `messages_zh_CN.properties`、`messages_en_US.properties`、`messages_zh_TW.properties`。

## 核心规范
1. **统一目录与命名规范**：
   - 所有模块的国际化文件统一放置在 `src/main/resources/i18n/` 目录下。
    - 文件名必须以 `messages` 结尾（如 `user-messages_zh_CN.properties`, `order-messages_en_US.properties`）。
     - **单个 Maven 模块只允许存在 1 组 basename（即 1 个命名前缀 + 三语文件）**，严禁在同一模块下并存 `a-messages_*` 与 `b-messages_*` 两套命名。
    - **在不与其他模块语义冲突的前提下，basename 命名应尽可能简短**（如优先 `universal-messages`，避免冗长的模块全路径前缀）。
     - **mapgis-common-core 模块固定命名**：使用 `messages_zh_CN.properties`、`messages_en_US.properties`、`messages_zh_TW.properties`，且不带模块前缀。
2. **Key 命名防冲突**：
   - 所有在配置国际化 Key 时，**必须加上模块前缀**，例如：`user.error.not.found`，防止被后加载的同名 Key 覆盖。
    - **Key 禁止使用连字符 `-`**，只允许使用 `.` 分隔，且在保证可读的前提下尽量简短。
    - **Key 段数上限为 6 段**（按 `.` 分隔统计），建议优先控制在 3-5 段。
    - **每段命名允许使用小驼峰（lowerCamelCase）**，不强制全小写；命名需语义明确，避免无意义缩写。
3. **MessageFormat 单引号规则（高优先级）**：
    - Spring `MessageSource` 默认按 `MessageFormat` 解析占位符。
    - **凡是参数占位符两侧需要英文单引号时，必须写成双单引号**，例如：`''{0}''`。
    - 错误写法：`service '{0}' not found`（`{0}` 会被当作普通文本，参数失效）。
    - 正确写法：`service ''{0}'' not found`。
4. **排除规则，不纳入“国际化”的整改范围**：
    - 枚举常量构造参数中的中文默认视为**展示标签/字典语义**。该规则仅适用于 `enum` 常量参数，不适用于业务异常、接口返回、校验提示、日志外对外文案等运行时消息。
    - 业务逻辑里的日志 (log.info, log.error)。
    - 代码里的注释 (JavaDoc)。
    - Swagger/API 文档注解。
    - **当前仓库默认排除的 4 个范围**（除非用户显式取消排除，否则不纳入国际化整改与清单统计）：
        - `mapgis-boot/mapgis-api`
        - `mapgis-boot/mapgis-module-gen`
        - `mapgis-boot/mapgis-portal-plugins`
        - `mapgis-boot/mapgis-module-portal/mapgis-portal-proxy-server/src/main/java/com/zondy/mapgis/portal/proxy/mcp`
5. **语言包与代码同模块归属规则（强制）**：
    - 国际化 key 必须与其主要 Java 调用代码放在**同一 Maven 模块**的 `src/main/resources/i18n/` 下，禁止“代码在 A 模块、key 在 B 模块”的跨模块承载。
    - 若同一 key 被多个业务模块复用，应下沉到明确的公共归属模块（如 common/base），并由该公共模块提供稳定 API；禁止继续挂在无关模块语言包中。
    - 国际化整改时，应优先执行“模块归属校正”（迁移 key 到调用模块）再做文案翻译和清理。
 
## 离线 i18n 质量检测（推荐）
为避免将质量检查绑定到服务启动阶段，建议在开发或 CI 阶段执行离线检测脚本。

- 脚本位置：`scripts/check_i18n_quality.py`
- 默认扫描目录：`mapgis-boot`
- 默认必需语言：`zh_CN`、`en_US`、`zh_TW`
- 检测项：
    1. 跨模块同名语言文件
    2. 单 Maven 模块出现多个不同 basename（禁止）
    3. 单文件重复 key
    4. 同 locale 跨文件重复 key
    5. 禁止无语言后缀 i18n 文件（如 `messages.properties`）
    6. 每个 basename 必须具备 `zh_CN`、`en_US`、`zh_TW`
    7. 三语文件 key 必须一致
    8. 代码中 `I18nUtils.getMessage("...")` 的 key 必须存在于语言包
    9. 语言包中的 key 必须被代码/资源引用（Java + 数据库迁移 SQL 双源校验）
    10. key 定义模块与 Java 调用模块必须一致（禁止跨模块承载）

### 关于“语言包 key 未被代码引用”的处理原则（强制）
- 该检测项默认用于**发现风险与清理候选**，输出为报告，不允许脚本或自动化流程直接删除语言 key。
- 对于数据库驱动国际化（如库表中存储 i18n key，序列化阶段再翻译）的场景，代码中可能检索不到直接引用，属于合法情况。
- 国际化 key 使用确认必须同时覆盖：
    - Java 代码直接引用（如 `I18nUtils.getMessage("xxx.yyy")`）
    - Java 校验注解语法引用（如 `@NotBlank(message = "{xxx.yyy}")`）
    - 数据库迁移 SQL 引用（`mapgis-boot/mapgis-server/src/main/resources/data/migration`）
- 处理流程必须为：`先报告 -> Java+SQL 双源确认 -> 决定保留或清理`。
- 若 key 在以上来源中均未命中，判定为可清理候选，应纳入清理。
- CI 建议：该项可作为告警或人工审批门禁，不应作为自动删词条动作触发条件。


执行方式：

```bash
python ./scripts/check_i18n_quality.py
```

可选参数：

```bash
python ./scripts/check_i18n_quality.py --root ../../../mapgis-boot
python ./scripts/check_i18n_quality.py --skip-duplicate-keys-cross-file
python ./scripts/check_i18n_quality.py --skip-no-suffix-files
python ./scripts/check_i18n_quality.py --skip-required-locales
python ./scripts/check_i18n_quality.py --skip-locale-key-consistency
python ./scripts/check_i18n_quality.py --skip-i18n-call-keys-exist
python ./scripts/check_i18n_quality.py --skip-all-bundle-keys-used
python ./scripts/check_i18n_quality.py --skip-key-module-alignment
python ./scripts/check_i18n_quality.py --prune-unused-bundle-keys
```
注意：以上命令中的路径为 skill 目录。
默认检查三语完整性与 key 一致性。

## 操作流程

### 第一步：在公共基础模块添加动态加载配置
在 Common 或 Core 模块中，创建或应用动态扫描配置类 `DynamicI18nBasenameAppender`，通过 `PathMatchingResourcePatternResolver` 扫描所有 `classpath*:i18n/*.properties`。

```java
public class DynamicI18nBasenameAppender implements BeanPostProcessor {
    @Override
    public Object postProcessBeforeInitialization(Object bean, String beanName) {
        if (bean instanceof AbstractResourceBasedMessageSource abstractMessageSource) {
            appendBasenames(abstractMessageSource);
        }
        return bean;
    }

    @Override
    public Object postProcessAfterInitialization(Object bean, String beanName) {
        return bean;
    }

    private void appendBasenames(AbstractResourceBasedMessageSource abstractMessageSource) {
        Set<String> dynamicBasenames = scanDynamicBasenames();
        if (!dynamicBasenames.isEmpty()) {
            abstractMessageSource.setBasenames(dynamicBasenames.toArray(new String[0]));
        }
    }

    /**
     * 动态扫描逻辑 (复用之前的逻辑)
     */
    private Set<String> scanDynamicBasenames() {
        Set<String> baseNames = new LinkedHashSet<>();
        Map<String, Set<String>> fileNameToLocations = new LinkedHashMap<>();
        try {
            ResourcePatternResolver resolver = new PathMatchingResourcePatternResolver();
            // 扫描所有 jar 包和类路径下的 i18n properties
            Resource[] resources = resolver.getResources("classpath*:i18n/*.properties");

            for (Resource resource : resources) {
                recordFileLocation(fileNameToLocations, resource);
                String uri = resource.getURI().toString();
                String baseName = extractBaseName(uri);
                if (baseName != null) {
                    baseNames.add(baseName);
                }
            }

            validateDuplicateFileNames(fileNameToLocations);
        } catch (IOException e) {
            throw new RuntimeException("Failed to load i18n resources dynamically", e);
        }
        return baseNames;
    }

    private void recordFileLocation(Map<String, Set<String>> fileNameToLocations, Resource resource) throws IOException {
        String fileName = resource.getFilename();
        if (fileName == null) {
            return;
        }
        fileNameToLocations
                .computeIfAbsent(fileName, key -> new LinkedHashSet<>())
                .add(resource.getURI().toString());
    }

    private void validateDuplicateFileNames(Map<String, Set<String>> fileNameToLocations) {
        StringBuilder duplicateDetails = new StringBuilder();
        for (Map.Entry<String, Set<String>> entry : fileNameToLocations.entrySet()) {
            if (entry.getValue().size() <= 1) {
                continue;
            }
            if (duplicateDetails.length() > 0) {
                duplicateDetails.append("; ");
            }
            duplicateDetails.append(entry.getKey()).append(" -> ").append(String.join(", ", entry.getValue()));
        }

        if (duplicateDetails.length() > 0) {
            throw new IllegalStateException("Duplicate i18n resource filenames detected. Identical i18n filenames are not allowed across modules: " + duplicateDetails);
        }
    }

    private String extractBaseName(String uri) {
        int i18nIndex = uri.indexOf("i18n/");
        if (i18nIndex == -1) {
            return null;
        }
        String path = uri.substring(i18nIndex);
        path = path.replaceAll("(_[a-zA-Z]{2,3}(_[a-zA-Z]{2,3})?)?\\.properties$", "");
        return path;
    }
}
```

### 第二步：封装国际化工具类 (I18nUtils)
为了方便在 Service、全局异常处理器等非 Controller 层随时获取国际化文本，建议在公共模块中封装一个工具类：

```java
import org.springframework.context.MessageSource;
import org.springframework.context.i18n.LocaleContextHolder;
import org.springframework.stereotype.Component;

@Component
public class I18nUtils {

    private static MessageSource messageSource;

    // 使用构造器注入
    public I18nUtils(MessageSource messageSource) {
        I18nUtils.messageSource = messageSource;
    }

    /**
     * 根据消息键和参数 获取消息 委托给spring messageSource
     *
     * @param code 消息键
     * @param args 参数
     * @return 获取国际化翻译值
     */
    public static String getMessage(String code, Object... args) {
        return messageSource.getMessage(code, args, LocaleContextHolder.getLocale());
    }
}
```

### 第三步：在具体业务模块中添加资源文件
开发者在各自负责的模块中独立开发，直接在 `src/main/resources/i18n/` 下新增对应三语文件。
例如，简体中文：`order-messages_zh_CN.properties`；美式英文：`order-messages_en_US.properties`；繁体中文：`order-messages_zh_TW.properties`。

### 第四步：批量生成 zh_TW

每次新增或修改 `zh_CN` 文案后，均执行脚本从 `zh_CN` 一键覆盖派生 `zh_TW` 文件。

- 脚本位置：`scripts/sync_zh_tw_from_zh_cn.py`
- 推荐执行方式：`uv run --with opencc-python-reimplemented python ./scripts/sync_zh_tw_from_zh_cn.py`
- 常用命令：

```bash
uv run --with opencc-python-reimplemented python ./scripts/sync_zh_tw_from_zh_cn.py
uv run --with opencc-python-reimplemented python ./scripts/sync_zh_tw_from_zh_cn.py --root ../../../mapgis-boot
uv run --with opencc-python-reimplemented python ./scripts/sync_zh_tw_from_zh_cn.py --json-output ../../../temp/backend-zh-tw-sync-report.json
```

生成规则：

1. 脚本使用 Python OpenCC 批量扫描 `mapgis-boot/**/src/main/resources/i18n/*_zh_CN.properties`。
2. 对每个 `zh_CN` 文件生成同路径下的 `*_zh_TW.properties`。
3. 文案值通过 OpenCC 从简体转换为繁体；key、注释结构和文件相对路径保持不变。
4. `zh_TW` 是三语验收的必选语言；后续每次 `zh_CN` 变更，都应重新执行脚本覆盖生成。

### 第五步：常见实战应用场景

#### 场景 A：在业务逻辑 (Service/Controller) 中使用
直接调用工具类返回对应语言的提示信息。

```java
@Service
public class UserService {
    public void getUser(Long id) {
        // 模拟用户不存在
        if (id == null) {
            // 传入参数替换 properties 文件中的 {0}
            String errorMsg = I18nUtils.getMessage("user.not.found", new Object[]{id});
            throw new RuntimeException(errorMsg);
        }
    }
}
```

#### 场景 B：整合全局异常处理 (Global Exception Handler)
将业务异常或系统异常的信息转换为国际化信息后返回给前端。

```java
@RestControllerAdvice
public class GlobalExceptionHandler {

    @ExceptionHandler(CustomBusinessException.class)
    public Result<String> handleBusinessException(CustomBusinessException e) {
        // 假设 e.getErrorCode() 返回的是 properties 中的 key
        String message = I18nUtils.getMessage(e.getErrorCode(), e.getArgs());
        return Result.error(message);
    }
}
```

#### 场景 C：参数校验框架 (Hibernate Validator) 国际化
Spring Boot默认集成的参数校验（如 `@NotBlank`, `@NotNull`）也可以直接读取国际化文件内容。需在注解 message 中使用 `{}` 包裹配置的 Key。

```java
public class UserDTO {
    // 使用大括号 {} 包裹 message 的 key
    @NotBlank(message = "{user.name.notBlank}")
    private String username;
}
```

#### 场景 C-1：`@Excel` 注解属性国际化（新增规范）
`@Excel` 注解的以下属性支持与 Validation 同规则的 `{key}` 写法：

- `name`
- `readConverterExp`
- `prompt`
- `defaultValue`

示例：

```java
@Excel(
    name = "{system.excel.user.nickName.name}",
    readConverterExp = "{system.excel.user.sex.readConverterExp}",
    prompt = "{system.excel.user.id.prompt}",
    defaultValue = "{system.excel.user.remark.defaultValue}"
)
private String nickName;
```

对应语言包示例：

```properties
system.excel.user.nickName.name=用户名称
system.excel.user.sex.readConverterExp=0=男,1=女,2=未知
system.excel.user.id.prompt=请输入用户编号
system.excel.user.remark.defaultValue=无
```

关键约束：

- 仅当值满足 `{xxx.yyy}` 形式时执行国际化解析；普通文本保持原样。
- `readConverterExp` 解析后的值必须满足 `k=v,k1=v1` 格式，否则视为配置错误。
- `@Excel` 对应 key 必须遵守“代码与语言包同模块归属”规则，禁止跨模块承载。
- 建议 key 命名采用：`<module>.excel.<class>.<field>.<attr>`，其中 `<attr>` 为 `name/readConverterExp/prompt/defaultValue`。

#### 场景 D：WebApplicationException 异常类国际化（重要）
`WebApplicationException` 及其派生类（`BadRequestException`、`InternalServerErrorException`、`NotFoundException`）会被全局异常处理器拦截，异常消息会直接返回给前端。**因此所有抛出这些异常的地方，消息内容必须使用国际化。**

**异常类说明：**
| 异常类 | HTTP 状态码 | 使用场景 |
|--------|-------------|----------|
| `BadRequestException` | 400 | 请求参数错误、格式不正确 |
| `NotFoundException` | 404 | 资源不存在、服务未找到 |
| `InternalServerErrorException` | 500 | 服务器内部错误、操作失败 |

**正确的国际化写法：**
```java
import com.zondy.mapgis.common.core.exception.web.BadRequestException;
import com.zondy.mapgis.common.core.exception.web.NotFoundException;
import com.zondy.mapgis.common.core.exception.web.InternalServerErrorException;
import com.zondy.mapgis.common.core.i18n.I18nUtils;

@RestController
public class ExampleController {

    // ❌ 错误写法：硬编码中文，无法国际化
    public void badExample() {
        throw new BadRequestException("参数不能为空");
    }

    // ✅ 正确写法：使用 I18nUtils 获取国际化消息
    public void goodExample() {
        throw new BadRequestException(I18nUtils.getMessage("module.param.empty"));
    }

    // ✅ 正确写法：带参数的国际化消息
    public void goodExampleWithArgs(String serviceName) {
        throw new NotFoundException(I18nUtils.getMessage("module.service.notFound", serviceName));
    }

    // ✅ 正确写法：InternalServerErrorException
    public void goodExampleForError(String detail) {
        throw new InternalServerErrorException(I18nUtils.getMessage("module.operation.failed", detail));
    }
}
```

**对应的资源文件示例：**
```properties
# module-messages_zh_CN.properties
module.param.empty=参数不能为空
module.service.notFound=服务''{0}''不存在
module.operation.failed=操作失败: {0}

# module-messages_en_US.properties
module.param.empty=Parameter cannot be empty
module.service.notFound=Service ''{0}'' does not exist
module.operation.failed=Operation failed: {0}

# module-messages_zh_TW.properties（由 OpenCC 从 zh_CN 派生）
module.param.empty=參數不能為空
module.service.notFound=服務''{0}''不存在
module.operation.failed=操作失敗: {0}
```

**关键规则：**
- 抛出 `WebApplicationException` 及其派生类时，**禁止**直接使用中文硬编码消息
- 必须使用 `I18nUtils.getMessage(key)` 或 `I18nUtils.getMessage(key, args...)` 获取国际化消息
- 消息 key 必须遵循模块前缀命名规范


#### 场景 E：`@Log` 注解属性国际化（新增规范）
在业务 Controller 层上的 `@Log` 注解同样支持国际化配置，需遵循与 Validation 一致的 `{key}` 写法。
由于 `@Log` `title` 属性不支持复杂占位解析，我们将统一拦截其 `title`。拦截器会自动提取大括号中的 key 并执行 `I18nUtils.getMessage()`。

**示例：**
```java
@Log(title = "{system.operlog.title.user}", businessType = BusinessType.INSERT)
@PostMapping
public Result<?> add(@RequestBody SysUser user) { ... }
```

**对应资源文件：**
```properties
# system-messages_zh_CN.properties
system.operlog.title.user=用户管理

# system-messages_en_US.properties
system.operlog.title.user=User Management
```

**关键规则：**
- 对应 key 必须采用 `<module>.operlog.title.<postfix>` 的简短全小写字母或小驼峰格式，**严禁使用无意义的数字/Hash 值作为后缀**。
- `title` 的国际化翻译会自动生效，由 `LogAspect` 中的切面负责将带有 `{xxx}` 的标题转换为多语言字符串保存入库。

#### 场景 F：数据库存储国际化
**数据库字段存储信息需要i18n，将存储字段修改为带有大括号的国际化key值（例如 `{menu.sys.user}`），在接口返回 JSON 给前端的那一刻，通过 Jackson 序列化器自动拦截并将key翻译为当前语言的真实文本。**

这种方案最优雅的实现方式是使用**自定义注解 + Jackson `StdSerializer`**。以下是完整的实施步骤和代码实现：

### 第 1 步：创建自定义注解 `@I18nTranslate`
创建一个注解，用于标记 DTO 或 VO 中需要被翻译的字段。

```java
import com.fasterxml.jackson.annotation.JacksonAnnotationsInside;
import com.fasterxml.jackson.databind.annotation.JsonSerialize;
import java.lang.annotation.ElementType;
import java.lang.annotation.Retention;
import java.lang.annotation.RetentionPolicy;
import java.lang.annotation.Target;

@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.FIELD)
@JacksonAnnotationsInside // 告诉 Jackson 这是一个复合注解
@JsonSerialize(using = I18nTranslateSerializer.class) // 指定自定义的序列化器
public @interface I18nTranslate {
    // 可以在这里加一些属性，比如默认值等，暂时留空即可
}
```

### 第 2 步：实现 Jackson 自定义序列化器
编写 `I18nTranslateSerializer`，它会在序列化带有 `@I18nTranslate` 注解的字段时被触发。它会读取字段的值（即 Code），然后调用我们之前封装的 `I18nUtils` 去获取真实翻译。

```java
import com.fasterxml.jackson.core.JsonGenerator;
import com.fasterxml.jackson.databind.JsonSerializer;
import com.fasterxml.jackson.databind.SerializerProvider;
import org.springframework.util.StringUtils;

import java.io.IOException;

public class I18nTranslateSerializer extends JsonSerializer<String> {

    @Override
    public void serialize(String value, JsonGenerator gen, SerializerProvider serializers) throws IOException {
        if (!StringUtils.hasText(value)) {
            gen.writeString(value);
            return;
        }

        try {
            // 判断是否为国际化 Key 格式 {key}
            if (value.startsWith("{") && value.endsWith("}")) {
                String key = value.substring(1, value.length() - 1);
                // 调用 I18nUtils 获取翻译，此时 I18nUtils 会自动从 LocaleContextHolder 获取当前语言
                String translatedValue = I18nUtils.getMessage(key);
                gen.writeString(translatedValue);
                return;
            }
        } catch (Exception e) {
            // 如果发生异常（比如 Spring 容器还没准备好），降级输出原始 Code
        }
        gen.writeString(value);
    }
}
```

*(注意：上面的 `I18nUtils` 就是你在前面国际化方案中封装的工具类，它内部持有 `MessageSource` 并使用 `LocaleContextHolder` 获取当前语言。)*

### 第 3 步：在业务 DTO/VO 中使用
在你的 Controller 返回给前端的对象中，给对应字段加上 `@I18nTranslate`。

```java
import lombok.Data;

@Data
public class MenuVO {
    private Long id;
    
    private String routePath;

    // 数据库查出来的 menuName 实际上是 code（例如: "{menu.sys.user}"）
    // 加上这个注解后，Jackson 在转换为 JSON 时会自动执行翻译
    @I18nTranslate
    private String menuName;
}
```

### 第 4 步：在资源文件中配置对应的 Code
在你的 properties 文件中配置这些字典值。

**`i18n/messages_zh_CN.properties`:**
```properties
menu.sys.user=用户管理
menu.sys.role=角色管理
```

**`i18n/messages_en_US.properties`:**
```properties
menu.sys.user=User Management
menu.sys.role=Role Management
```

---

### 测试效果
假设数据库 `menu` 表里有一条记录：
`id=1, route_path="/sys/user", menu_name="{menu.sys.user}"`

1. **当前端发送请求，且 Header 中带有 `Accept-Language: zh-CN` 时**，接口返回的 JSON 将是：
```json
{
  "id": 1,
  "routePath": "/sys/user",
  "menuName": "用户管理"
}
```

2. **当前端发送请求，且 Header 中带有 `Accept-Language: en-US` 时**，接口返回的 JSON 将自动变成：
```json
{
  "id": 1,
  "routePath": "/sys/user",
  "menuName": "User Management"
}
```

### 这种方案的优势
1. **彻底解耦**：Service 和 Controller 层不需要写任何翻译代码，查出来直接塞进 VO 返回即可。
2. **前后端语义对齐**：使用 `{key}` 指明这是一个国际化标识符，便于代码理解和质量检测工具扫描。
3. **性能极高**：只在最终向外输出 JSON 流的最后一刻进行替换，避免了在业务逻辑中循环处理 List 的开销。

## 总结与最佳实践
- **按模块拆分**：多模块项目中，严格遵守 `i18n/xxx-messages` 规范，按模块拆分 properties 文件。
- **编码规范**：确保所有 properties 文件使用 UTF-8 编码，防止中文乱码（IDEA 用户请勾选 `Transparent native-to-ascii conversion`）。
- **前端配合**：确保前端发起 Axios/Fetch 请求时，在 HTTP Request Header 中正确携带了 `Accept-Language` 头（如 `zh-CN`、`en-US` 或 `zh-TW`）。

## 检查清单
- [ ] 国际化资源文件是否已存放到 `i18n/` 目录下，并使用 UTF-8 编码？
- [ ] 资源文件名是否符合 `xxx-messages` 格式？
- [ ] 单个 Maven 模块是否仅保留 1 组 basename（即一套 `xxx-messages_zh_CN/en_US/zh_TW`）？
- [ ] 在不冲突前提下，basename 是否已尽可能简短？
- [ ] 词条的 Key 是否包含了所在模块的前缀名称（如 `order.payment.success`）？
- [ ] 词条的 Key 是否满足“最多 6 段（按 `.` 分隔）”？
- [ ] 词条每段命名是否语义清晰，且允许使用 lowerCamelCase（不强制全小写）？
- [ ] 参数占位符若需显示英文单引号，是否统一使用 `''{0}''` / `''{1}''`（而不是 `'{0}'`）？
- [ ] `@Excel` 的 `name/readConverterExp/prompt/defaultValue` 若使用国际化，是否统一采用 `{key}` 形式？
- [ ] `@Log` 的 `title` 若使用国际化，其 key 是否已优化且未使用无意义字母数字或 Hash 后缀？
- [ ] 数据库存储的国际化标识符，是否统一采用 `{key}` 格式？
- [ ] `@Excel.readConverterExp` 的国际化值是否满足 `k=v,k1=v1` 结构？
- [ ] 是否已将“enum 常量参数中的中文展示文本”作为排除项，仅对非 enum 运行时文案执行国际化整改？
- [ ] 非 Web 上下文中调用 `I18nUtils` 时，是否注意请求头丢失的问题？
- [ ] **所有抛出 `WebApplicationException`（含 `BadRequestException`、`NotFoundException`、`InternalServerErrorException`）的地方，是否都使用了 `I18nUtils.getMessage()` 获取国际化消息？**
- [ ] 是否已同步维护 `zh_CN + en_US + zh_TW` 三语文件，且三语 key 与占位符一致？
- [ ] 本轮若修改了 `zh_CN`，是否已通过 `scripts/sync_zh_tw_from_zh_cn.py` 使用 OpenCC 从 `zh_CN` 一键覆盖生成 `zh_TW`，而不是手工并行维护？
- [ ] 对“语言包存在但代码未直接引用”的 key，是否已完成 Java 代码 + 迁移 SQL（含注解 `message="{xxx.yyy}"`）双源核查？
- [ ] 双源核查仍未命中的 key，是否已纳入清理？
- [ ] 是否已校验“key 与 Java 代码同模块归属”，不存在跨模块承载（代码在 A、key 在 B）？
- [ ] 是否已执行 `scripts/check_i18n_quality.py` 并确认检测项全部通过？
