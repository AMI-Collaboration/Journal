(define (problem ensure_lighting_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    light_switch - object
    wall - object
  )
  (:init
    (at robot2 wall)
    (at-location light_switch wall)
    (inaction robot2)
  )
  (:goal
    (and
      (switch-on robot2 light_switch)
    )
  )
)