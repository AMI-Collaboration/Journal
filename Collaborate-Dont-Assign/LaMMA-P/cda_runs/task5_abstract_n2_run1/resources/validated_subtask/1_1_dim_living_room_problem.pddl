(define (problem dim_living_room_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    LightSwitch - object
    Lamp - object
    livingRoom - object
  )
  (:init
    (at robot2 livingRoom)
    (at-location LightSwitch livingRoom)
    (at-location Lamp livingRoom)
    ;; Remove inaction since it's contradictory with required preconditions.
  )
  (:goal
    (and
      ;; Ensure goals are achievable from initial conditions and domain actions.
      (switch-off robot2 LightSwitch)
      (switch-on robot2 Lamp)
    )
  )
)