(define (problem secure_living_room_robot2)
  (:domain robot2)
  (:objects
    robot2 - robot
    tv - object
    stereo - object
    livingRoom - object
  )
  (:init
    (at robot2 livingRoom)
    (at-location tv livingRoom)
    (at-location stereo livingRoom)
    ; Remove the inaction predicate to allow actions to occur
  )
  (:goal
    (and
      (switch-off robot2 tv)
      (switch-off robot2 stereo)
    )
  )
)